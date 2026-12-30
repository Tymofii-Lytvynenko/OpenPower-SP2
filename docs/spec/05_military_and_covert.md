# Spec 05 — Military, Research, Combat & Covert Operations

## Research funding and partnerships

The annual research budget uses the treasury's research cost, including the
saved ratio and demand base. The four branch amounts in the source record
can sum to a different total. Their relative weights and the share assigned
to each supported track determine the current amounts shown in Unit Research
and used by the server. The client only requests changes in shares.
A stopped program preserves its saved weights and advances no tracks. On
restart a blank record splits funds equally between branches and then
between the eligible tracks of each branch.

The SDK client scales branch funding when refreshing a visible window
(`sp2_unit_research_window.cpp` lines 553–584, 1148–1195). Applying that
projection independently of window visibility is an OpenPower modeling
decision. The original server's handling of stale allocations with the
window closed still needs an independent replay. Sparse scenarios retain
their explicit annual expense or unscaled tracks when no basis is available.

Each active type 15 partnership adds 1% of the other active side A members'
annual spending to effective research. This uses the coefficient in
`sp2_constants.h` line 763. The nearby server comment says 10%, in conflict
with the constant used by the calculation. Type 11 is weapons trade.
The bonus multiplies track funding for progress without changing budget
authority or adding cash. See `sp2_data_control_layer.cpp` lines 2827–2878
and `sp2_country_data_holder.cpp` lines 1137–1153.

## Strategic inventory

Fresh v7 worlds read both counted lists after the 27 resources and before
research. The 29-byte record holds the ID, design, owner, quantity, two
position floats, a submarine flag and a carrier ID. The design precedes
the owner in these saves. The SDK header declares the fields in a different
order. Verify against the enclosing country, type 20 or 18, and for the
second list the carrier's unit, owner and design. Reject duplicate IDs,
zero quantities and broken links. Store the six non-position fields in
`sp2_missiles`. A checkpoint without this table keeps an unknown inventory.
An empty imported list establishes a count of zero.

SDK `Server/Source/sp2_general_event_handler.cpp:216–230` weights both
lists by quantity and excludes zero totals. The referenced `Megatons()`
body is unavailable. The Free Play map estimates relative strength from
the installed `missile_damage` characteristic for each design's type and
level. The two types share the same scale in the local installation.
The map gives ordinal ranks only. No physical yield is inferred. Missing
or ambiguous design weights suppress the menu choice. This estimate has
no role in combat, research, targeting, readiness or foreign policy.

See `tests/production_strategic_inventory.py` for carrier validation,
blocked orders and the save/restore comparison. The eight local captures
have identical counts and do not test depletion or replenishment.

## Strategic reserve deployment

An order for a domestic type 20 design requires completed research
and an enabled world option. Both the production window and the
authoritative command check eligibility before payment. Production
delivers the unit to the permanent reserve. This leaves the strategic
inventory unchanged until the player deploys the stack.

Use the existing capital or map order. Recheck the owner, reserve,
training, type, world option, current territory control and destination
on the server. Require a known strategic roster. The conventional
foreign reserve planner has no permission to convert these stacks.
For a valid transfer, allocate one ground inventory ID per item from
the shared unit and inventory ID space. Keep the design and owner,
record the selected region and game coordinates, clear any listing
and remove the original stack. Keep its permanent group even if empty.
Do this in one military transaction without an arrival timer. A repeated
order on the removed unit is invalid. See SDK 1.5.7
`sp2_data_control_layer.cpp` lines 2260–2277 and 2635–2726.

Persist the highest ID issued in `sp2_unit_last_id`. Production,
partial purchases, split stacks and strategic deployment share the
counter. Restore it even when the last issued entry has since been
removed. For older saves, start at the largest surviving unit or
inventory ID. Earlier retired IDs cannot be reconstructed from those
saves.

Preserve older records with unknown positions as null. Reject ambiguous
IDs, a missing inventory or a single stack larger than one million
items before allocating output rows. This last bound is a local memory
guard. The reference game has no established limit here.

For upkeep, remove the old reserve charge including any sale discount.
Add the parked rate times the transferred design cost and quantity.
The rate follows `sp2_data_control_layer.cpp` lines 7734–7804. The design
cost approximates the incremental StrategicForces value because the SDK
declares the method without its body. Preserve the existing base for
other units and imported inventory. Synthetic roster rebuilds include
the separate ground inventory and avoid charging the carrier design
twice. This transfer does not establish
destination readiness, submarine provisioning or permission to launch.

## Imported unit strength

The v7 value after the unit ID is aggregate HP. Import it unchanged as
`sp2_units.hp`. Resolve the design and its simulation type from the
installed military definitions. Compute `qty` as ceiling division of
aggregate HP by HP per unit, preserving partially damaged units. Missing,
ambiguous or nonpositive HP metadata cannot establish the count. See SDK
`sp2_unit_productor.cpp` lines 345–366 and `sp2_combat_arena.cpp` lines
894–900. Use `qty` for personnel, unit inventory, combat, valuation and
market transfers. The independent upkeep comparison is
`tests/reference_unit_counts.py`.

Only a new BYOD import interprets the v7 word. Do not divide checkpoint
quantities again. An earlier OpenPower save can mix imported values with
new production, battle survivors and market transfers. It lacks a reliable
per-record provenance marker. Reload preserves that roster. Start a new
world from the local source for corrected quantities.

The day-zero capture has 9,362 records. Their 101,001,185 HP represent
8,648,743 units including personnel. All eight local captures contained
whole units. Fixtures cover the partially damaged case. Of 174 positive
annual upkeep quotes, 82 match the calculation within relative tolerance
1e-5 and 84 within 1%. Using raw HP matched none within 1%. For Albania
the calculation changes from 10,739,301,601 to 87,550,458 against a
saved 87,550,464. The residual expenses remain unattributed.

## Imported sale listings

Use the saved market for a fresh v7 world. The reserve group also holds
purchases, deliveries and trainees, so reserve membership alone cannot
establish that a unit is for sale. The static database does not describe
a later market. Keep existing OpenPower checkpoints unchanged.

The v7 reader identifies a unique producer record by the saved clock,
positive next request ID and country count. Follow the per-country queues
in SDK 1.5.7 `sp2_unit_productor.cpp` lines 721–753. Read the counted
[48-byte active requests](#imported-production-orders), check the dirty
flag, skip the counted 32-byte client statuses and retain the last unused
capacity fraction. These widths are specific to v7. Skip the three
objective vectors, nuclear news set and casualty map before reading
the sale set. See `sp2_game_objective_evaluator.cpp` lines 1107–1116
and `sp2_data_control_layer.cpp` lines 8150–8165. Validate the next
planner clock and country vector length against `sp2_combat_planner.cpp`
lines 956–968. Reject ambiguous anchors, invalid lengths, duplicates and
IDs outside the owner's reserve. Sort the hash set by unit ID for stable
local row keys.

In the eight installed USA captures, seven have 540 offers. The final
capture adds unit 24 and contains two populated production queues. In
a new production session a partial purchase of unit 17 left 17 units
available. Buying those after restore removed the listing and matched
all 27 tables from the uninterrupted session. See
`tests/production_market_stock.py` and `tests/test_market_save_decoder.py`.

## Imported production orders

For a fresh v7 world, restore each builder's active list in its saved
order. Preserve request, builder, buyer and design IDs, wanted and
shipped quantities, accumulated production including fractional units,
elapsed setup time, technical bonus, speed and priority. The notification
timestamp can be uninitialized. Skip it and the transient activity flag.
See `Server/Include/sp2_unit_productor.h` and `sp2_unit_productor.cpp`
lines 126–243. An exact final unit can await shipment because the original
producer uses a strict threshold above one. Its local estimate includes
the next allocation. Reject duplicate or out-of-range IDs, unknown
designs, inconsistent quantities, invalid modifiers and nonfinite work.

Persist the next ID as the last assigned ID plus one even when a queue
has drained. Use the saved capacity fraction until the first allocation.
Never replay an order at import. The saved balances and military reserve
already reflect the order. The list of client statuses can be stale and
can contain the same order for both parties. It does not authorize a
second delivery. Existing OpenPower checkpoints remain self-contained.
An omitted queue cannot be recovered from balances alone.

On the installed `usa_day_375_approx.gss` snapshot at day 344.25,
Australia has a request for 32,044 infantry and Austria for 13,601.
The cached original status values are 139 and 65 days. Local daily
allocation delivered in 138 and 64 days respectively, matching the
local estimates. The cached countdown is not a measurement of original
delivery time. After a day-11 save with both orders partially delivered,
the restored and uninterrupted worlds agreed on all 32 tables at the
last delivery. Run `python -m pytest -qs tests/production_saved_orders.py`
with the installed files. For the native check, run
`tests/native_client_smoke.py` from the engine with
`OPENPOWER_NATIVE_MOVEMENT_ONLY=1` and `OPENPOWER_NATIVE_FACTORY=imported`.

## Population changes outside the daily update

Infantry production removes working-age civilians in the destination
country. Cancellation returns the undelivered quantity. Disbanding a
completed infantry stack returns its remaining people. The existing
allocation uses political ownership, caps debits at local working-age
counts and assigns integer remainders deterministically. An occupied
home region still contributes population, but its output is unavailable
to the home country while occupied.

SDK 1.5.7 `sp2_data_control_layer.cpp` lines 5076–5209 and 5378–5387
scale each regional resource by one plus the signed local change divided
by the previous regional population, using REAL32 arithmetic for the
ratio. A zero-population region contributes no weight. Enrollment and
release are separate effects. Rounding and redistribution can prevent
an exact reversal of production even when the headcount is restored.

At the command boundary, recompute group counts, age totals, controlled
population, weighted indicators and controlled supply. Reuse the same
national demand, automatic trade, market share and income-tax refresh
as a control change with no manual order multiplier. This does not post
a trade or advance any country cursor. Older saves without production
vectors keep the previous controlled population until the scheduled
production calculation consumes that baseline.

Abstract strategic events apply each pending entry in queue order. The
current political owner receives the demographic update. The region's
production vector and older individual production fields share the
existing abstract multiplier. Preserve column types, reduce quantities
with integer truncation per event and recompute national indicators once
per affected country. The SDK infrastructure factor has source evidence.
For each such event, debit the current owner's
[recruitment allowance](02_demographics_and_infra.md#recruitment-allowance)
using the actual whole-person loss, the region's previous working-age
share and the 0.75 eligibility factor. Use single precision and truncate
each event separately. When only one working-age resident remains, a
positive loss debits one. See `sp2_data_control_layer.cpp` lines
5226–5237. This fraction does not apply to direct enrollment or release.
The game-specific population and resource fractions are approximations.
No original blast geometry or real-world damage estimate is implied.

Run `python -m pytest -qs tests/production_population_changes.py` with
the installed world. The country sweep exercises the shared accounting
function. The continuation check orders and cancels infantry through the
session and injects two pending events into an isolated fixture. It does
not exercise the separate strategic launch interface. A second session
check waits for the first shipment, saves, then cancels on both branches.
The installed day-11 case delivered 125 of 10,000 and returned 9,875.
Both branches rejected a repeat and matched all 30 tables two days later.

## Annual roster expenses

A training completion or delivery previously replaced the saved upkeep
of every nation with a fresh estimate. On an isolated five-year slot a
single grade change on Albanian record 27 changed the quote of 173
unrelated active countries. Country 1 moved from 100,020,592 to
140,748,484.61. This was an injected queue completion on a copy of the
slot to isolate the calculation. It was not a player-issued order.

The module now owns the shared pricing functions in
`systems/roster_costs.py`. The original military pricing entry points
remain available. The following rules govern updates.

- For v7 quantities, compare units before and after the event by owner,
  design, grade, group status and reserve multiplier. Cancel matching
  integer quantities before pricing the difference at current development
  and government rates. Add the difference to the existing annual quote.
  This preserves the portion of the source quote outside the change.
- SDK 1.5.7 `sp2_data_control_layer.cpp` lines 7723–7805 and
  `sp2_constants.h` lines 624–630 apply an extra factor to units in the
  production reserve. Listed units cost 0.10 times the reserve rate.
  Otherwise trainees cost 2.5 times that rate until completion. A new
  grade and the end of training take effect together. Leaving the market
  removes the discount once, including when deploying from a listing.
- Deliveries affect recipients, used purchases affect buyer and seller,
  and disbands affect owners. Casualties include losses of the last unit.
  The separate design value, where present, still reflects the surviving
  roster. Scenarios without imported expenses can build a full estimate.
- Older imported worlds with unknown quantity basis keep their quotes.
  Missing prices or ambiguous ownership also prevent an unsupported
  replacement. Missile costs and other unexplained differences in the
  starting quote remain unreconciled.
- In two countries a single listing discount exceeded the entire
  imported annual expense. The module limits the visible expense to zero
  and saves any excess reduction per owner in
  `sp2_unapplied_upkeep_reductions`. The next priced change includes
  that remainder. This is a local accounting safeguard for inconsistent
  opening data. The original game's treatment is unverified.
- These calculations post no cash. Training fees, sale receipts and order
  charges remain separate transactions. The budget settles the revised
  expense.

In the injected completion, the corrected change for Albania was
327,695.85 instead of 17,681,728.71. Every other active country's
annual quote stayed unchanged.

On a copy of the five-year slot, purchasing four units from Albanian
record 39 previously raised both annual quotes. The US buyer went from
100,020,592 to 141,079,888.04. With the differential calculation its
quote reached 100,351,995.43. Listing reduced Albania’s quote from
87,550,464 to 81,131,917.63 and the sale lowered it to 81,080,976.79.

For country 55, listing reserve record 2298 and withdrawing it without
a buyer previously turned 604,473.75 into 1,815,476.38 when the negative
result was discarded. With the remainder preserved, withdrawal restores
604,473.75 even after saving and loading. The analogous round trip for
country 173 and record 9519 recovered 41,717,468 on a five-year copy.

The installed-world tests train units 32 and 41 together and separately, sell part of record 39, deliver
a production order and follow a conflict through day 234. They check
unrelated countries directly, as well as comparing restored state.
See `tests/test_roster_cost_scope.py`, `tests/production_inventory.py`,
`tests/production_delivery.py` and `tests/production_movement.py`.

## Imported training and deployment

The opening day is the committed minute cursor divided by 1,440. Initialize it
before accepting any paused command. On older checkpoints, supply it only
when absent. Partial days shown in the HUD have yet to settle. A course
ordered on pause in the late v7 world now runs from day 344.25 to 374.25.
Previously it started at zero and finished on the first daily update.
Existing deadlines are retained because their intended start cannot be
recovered reliably.

SDK 1.5.7 `sp2_unit_mover.cpp` lines 2815–2915 place the reserve vector,
per-country deployments, training, bombardment IDs and combat arenas
before the producer. Locate the complete, unique reserve vector from the
independently decoded group roster. Require the block to end exactly at
the producer offset. Active combat arenas remain unsupported.

- Match each deploying group once to its owner. Read the group ID,
  four alignment bytes and a REAL64 deadline (`sp2_unit_mover.h` lines
  40–44). For a naval deployment without a saved destination ID, require
  the saved REAL32 position to match an eligible coast or receiving fleet
  under the normal control checks.
- Read the unit ID, REAL32 completion and start days, and previous grade
  (`sp2_data_access_layer.h` lines 83–89). Require a unique, unlisted
  reserve unit at that grade. Resume the course without charging again.
- The existing daily scheduler settles a deadline at or before the
  committed day. The SDK checks strictly after the deadline (lines
  1266–1292 and 1323–1343 in the mover). Equality remains a timing
  difference.

All nine local original saves had empty deployment and training lists.
Run `python -m pytest -qs tests/production_inventory.py tests/production_unit_activity.py`
with the installed data and a temporary profile. The second test modifies
only a temporary copy. It checks three refusals against the current
tables after rollback, saves during both orders, then compares 31 tables
after resuming with different step sizes. The late paused order compares
33 tables. For the native reserve workflow, run `tests/native_client_smoke.py`
with `OPENPOWER_NATIVE_MOVEMENT_ONLY=1` and `OPENPOWER_NATIVE_DEPLOY=activity`.
Check the remaining two days, disabled training and deployment actions,
one grade increase and the accepted capital deployment.

## Group training from the two rosters

A confirmed `train_unit` includes the first selected ID and the ordered
tuples of unit ID, source group, quantity and grade. The server accepts
legacy single-unit requests too. For a quote, check all four fields on
every record before changing any table. Reject duplicate or foreign
units, incompatible grades, active courses, sale listings, assigned
missiles, ballistic missiles, deploying units and participants in an
active battle. A stale second member cannot charge or move the first.

Return the accepted selection to the permanent reserve, update counts,
remove emptied field groups, charge the total once and synchronize
upkeep for the owner. Each record advances one grade at its own deadline.
The confirmation reports the maximum duration because courses overlap.
The fallback times of 30, 60 and 120 days and prices of 500, 1,500 and
4,000 per item remain approximations. The compiled schedule is unavailable.

The two installed orders for units 32 and 41 cost 5,217,000 in total.
The grouped order produced the same amount. In each case, a day 29
checkpoint matched all 28 tables on days 30, 59 and 60. The recruit
finished first. See `tests/production_inventory.py` and SDK
`sp2_unit_mover.cpp` lines 2665–2756.

## Group readiness

Right-click a selected friendly marker. Change status (101100) offers
Park, Ready and Fortify (101105–101107) when an order changes at least one
selected group's current plan. Each eligible group receives its own command.
The server rechecks authority, ownership, deployment, combat and roster.
The existing unit list shows the target and days remaining while a change
is pending. A repeated order cannot restart the timer. Requesting the
current status cancels a pending change.

Park takes two days. Leaving Parked requires four days, or two under
military dictatorship. Fortify takes two further days from Ready. A
fortified group can return to Ready immediately. A standing order stops
movement at the last reached position. Switching between readiness and
movement retains time already spent preparing. Advancing a time interval
across both stages consumes each part once. The module settles on the
military clock at the deadline. The SDK's first callback strictly after
the deadline can differ within a day.

Worlds imported with `sp2_unit_quantity_basis=aggregate_hp_v7` apply
the changed groups' annual upkeep difference on crossing the Parked
boundary. Existing unrelated charges remain intact. Legacy checkpoints
retain the old quote. Cash still settles through the budget. The timing
approximates the scheduled country update in SDK `sp2_world_behavior.cpp`
line 1724. Exact agreement on the intervening days remains unverified.

See SDK `sp2_background_earth.cpp` lines 327–359, 3833–3840 and 8389,
`sp2_data_control_layer.cpp` (client) lines 680–706 and `sp2_unit_mover.cpp`
lines 49–51, 1127–1155 and 1372–1545.

## Splitting a group

The server receives source group ID, source quantity and a set of
unit ID and quantity pairs. It rejects a changed total, foreign or
duplicate rows, empty sides and active routes, readiness changes,
battles, training or sales. Deployments require a known region.
Splitting is an immediate command. A second submission against the old
total fails. The total is a precondition, not a permanent order identifier.

SDK `sp2_data_control_layer.cpp` lines 7380–7500 place a new Ready
group at the same position. OpenPower keeps the existing ID for whole
stacks. It allocates partial stacks in source ID order and takes full
unit HP for each transferred item. The source keeps the damage.
The SDK's group routine pools HP by design. We keep separate records
for different training levels and preserve each selected record's HP.
Partial transfers of missile carriers with attached missiles are blocked
until missile distribution is supported. A parked source incurs the
Ready upkeep difference only for the transferred units. The older
checkpoint exception under Group readiness also applies.

## Overland movement

The earth menu's Move action (101126) operates on the selected deployed
groups, following SDK Client/Source/sp2_background_earth.cpp lines
4146–4159 and 8192–8199. The module sends an independent command for
each eligible group, so one rejection does not cancel another group's
accepted order. The server checks the player,
roster and deployment. It chooses the nearest start and end vertices,
then searches directed edges by distance multiplied by the entry cost
of the military controller. Own territory costs 1, allied or permitted
territory 2, and hostile territory of the destination controller 10.
Other hostile transit and neutral borders without permission are
excluded. See SDK 1.5.7 Server/Source/sp2_unit_mover.cpp lines 35–45,
62–180, 1572–1643, 1772–1805 and 1832–1899.

The military access agreement (type 2) grants reciprocal passage once
both countries consent. Each side has one member. The original description
(GST 100644) names both parties. The order in QuickTreatyWindow specifies
the requester, not a one-way movement restriction. The description also
mentions a restriction on stopping. The SDK mover admits an access partner
as a destination at lines 1577, 1616–1632 and 1659–1662. Preserve that
observed code path pending an independent original-client replay. Peaceful
arrival leaves political and military control unchanged. War overrides
the permission. A withdrawn or suspended member loses the permission on
the next entry check unless a separate agreement still grants passage.

### Leaving after passage ends

An ordinary Move order may take a group already inside a neutral host
to a peaceful destination that the group can enter. The server checks
the destination before admitting the source controller's vertices. SDK
`sp2_unit_mover.cpp` lines 1849–1864 reconnect the blocked origin at
enemy cost. The module uses that cost only for pathfinding. Reconnecting
the origin creates no war, occupation, treaty or new right of entry.

The planner allows a contiguous prefix inside the original military
controller's territory. It rejects re-entry, third-country shortcuts
and attacks from a blocked origin. The optional `return_from` field on
`sp2_unit_groups` records that controller until arrival, replacement or
cancellation. Older saves without the field retain normal access checks.
An intermediate step inside the host requires that the group still be
inside and the next border remain peaceful. A hostile or inaccessible
destination stops the group before entry. A voluntary Move does not
apply the automatic rendezvous of treaty-ordered withdrawal.

This exit rule also applies to peaceful crossings. The SDK references
political control and timed protection. The module does not grant a second
corridor through the political owner's other regions or simulate those
protection timers. See the [guest replay](../history/free_play_readiness.md#return-after-passage-ends).

### Peaceful crossings

SDK 1.5.7 `sp2_unit_mover.cpp` lines 103–128 and 1647–1665 permit water
for standard groups at peace travelling to their own, allied or permitted
territory. The existing globe Move command still takes a land destination.
If the directed land search fails, retry with water cost 1 and the
original directed shore links. Land preference preserves existing routes
but may give a different result from a combined shortest-path search.
The departure exception never permits a landing back in a blocked host.
Treaty withdrawal keeps its own and allied destination restrictions.

Each water vertex costs one provisional travel day, followed by the usual
day for the landing region. Persist the vertices, destination, remaining
time and last land position. Commit the crossing at landfall after checking
the roster and live entry rights. During transit the marker and field
presence remain on land. Cancellation leaves the group there. The group
cannot enter naval combat or take control of water. A war involving the
mover cancels an existing peaceful passage even if support happens to be
available. See the [crossing replay](../history/free_play_readiness.md#peaceful-crossings).

### Wartime crossings

SDK 1.5.7 `sp2_unit_mover.cpp` lines 1667–1756 condition water access
on the moving country's fleet. The server first tries the land route.
If water is necessary, including for a domestic order or a negotiated
withdrawal, use the first graph vertex of the final region as the target
location. At least one deployed fleet of the mover must be within 750 km,
including the boundary. Reuse the offshore eligibility check for a live
destroyer or aircraft carrier outside active fleet combat. Fleet distance
uses the same great-circle calculation as reserve deployment.

With no deployed hostile fleet, proximity suffices. Otherwise the SDK
loop allows a supporting fleet when a hostile fleet is more than 1,500 km
away and the moving group's value does not exceed that supporting fleet's
capital ship value. The loop tests each pair, despite a comment about the
nearest ship. One qualifying pair suffices. Each supporting carrier or
destroyer record contributes its design cost once. The comparison in code
has no factor of three. The unavailable `GUnitGroup::Value` is approximated
by the military ledger's sum of quantity times design cost. Missing prices
cannot authorize a priced crossing.

Evaluate all hostile countries together to avoid order-dependent absence
of opposition. Each existing globe order covers one deployed group.
Never pool the values of separate fleets. These choices and multi-group
behavior need comparison against an original replay.

Evaluate the attack after the proposed declaration and its defensive
obligations, in the same transaction. Rejection rolls the declaration back.
Only the server can set the saved `wartime_passage` tag. Recheck eligibility
at each landfall using the pre-arrival snapshot. Loss of support leaves
the group at its last land stop. An eligible replacement fleet can supply
support. The tag clears on replacement, cancellation or the final crossing.
A defended arrival uses ordinary field combat. Exact transport speed and
interception at sea remain open. See the [wartime replay](../history/free_play_readiness.md#wartime-crossings).

### Route execution

The module uses Dijkstra's algorithm with vertex ID tie breaking.
Filter permitted directed edges before the search. Validate every
remaining distance, including unreachable links, then group destinations
and distances by source in Polars. The search reads those lists only for
expanded vertices. Equal-cost destinations retain the original tie rules.
Distinct vertices in the same region can be disconnected. Collapse
consecutive visits within a land region only after finding the path. Persist
each remaining region and exit vertex, the chosen city and elapsed
progress. On entry, check live access before changing position, stopping
for combat or taking uncontested military control. An inaccessible
border cancels the remainder at the last legal position. A frame spanning
multiple stops settles simultaneous entries together and carries any
remaining time forward.

An order on a parked group retains its status, position and upkeep during
the four-day transition to ready. Military dictatorship halves that delay.
The first travel leg starts only when readiness completes. Rerouting during
preparation retains the remaining time. Cancelling before readiness leaves
the group parked. The timer in move_days_remaining describes the current
stage. The military cursor starts at the imported whole-minute timestamp
so time before the first order cannot accrue to new movements, research or
production. Existing checkpoints retain their saved military cursor.
See sp2_unit_mover.cpp lines 49, 1129–1172, 1518–1524 and 2208–2225
and includes/common_lib/sp2_constants.h line 978.

Travel takes one day per entered region. The SDK calls MilitaryMoveDelay
and MilitarySpeed but does not establish their complete calculations here.
The additional infrastructure delay, terrain speed, exact sea movement and
special crossings remain unverified.

## Fleet movement

The same Move command accepts a water destination for a deployed fleet.
A zero region by itself cannot establish deployment. Require a positioned,
available group with a nonempty living roster owned by its country and
classified as naval by the design and type tables. Keep reserves separate.
Resolve a surface click or drop to the nearest water vertex by great-circle
distance. The server validates the vertex and computes a directed route
using only links between water vertices with distance as the cost.
Persist each vertex, even though the corresponding region IDs are all
zero. Water arrivals never change territorial control or create combat
between unrelated groups sharing region zero.

SDK 1.5.7 Server/Source/sp2_unit_mover.cpp lines 103–128, 185–232
and 1832–1899 support water costs, a speed multiplier of 0.25 and
nearest-vertex lookup. The provisional rule applies this multiplier
to one leg per day after readiness. Four days per water leg is an
approximation. Exact speed in km/day, continuous map positions, canal
access and embarkation remain unverified.

## Fleet contact

Earth Attack (101127) applies to a visible foreign fleet. The player
selects a deployed fleet and right-clicks the target. The request names
the group and its owner. The server checks both rosters, ownership,
readiness, access and war status. It fixes the destination to the current
target coordinates, routes over the water graph and rolls back a new
declaration if no route exists. Peace cancels the attack. Moving a
target after dispatch does not move the destination.

SDK 1.5.7 Client/Source/sp2_background_earth.cpp lines 3881–3891 and
8140–8155 dispatch Attack. Server/Source/sp2_unit_mover.cpp lines
1581–1611 call for declarations against neutral units near a water
destination. In this module only the explicitly selected owner can
receive a new direct declaration. Nearby neutral ships cannot silently
become additional targets. Alliance and military access checks still apply.

Server/Source/sp2_unit_mover.cpp lines 315–363 and 913–1094 and
includes/common_lib/sp2_constants.h line 714 support hostile contact,
a midpoint and a squared threshold of 0.25². At each water arrival and
interior encounter, compare positions at the same game time. Wrap longitude
at the date line. Resolve eligible pairs in group ID order, stop their
routes and retain the contact point and fleet IDs on the arena. Nearby
reinforcements must pass the same domain, distance and side checks.
A fleet may fight in one arena at a time. Roster, battle strategy,
casualties, readiness, withdrawal, peace and map position use local
membership. No sea victory changes territorial control.

An active sea battle stores only the fleets still fighting at that
contact. Remove each departing fleet on peace, completed retreat or
loss of its last unit. A country with another fleet in that battle
keeps its place. Retain historical participants and casualties separately.
SDK `sp2_combat_arena.cpp` lines 803–870 remove the group and drop the
actor when its last group leaves. See also `sp2_data_control_layer.cpp`
lines 6172–6195 for country withdrawal.

On loading an older checkpoint, intersect each active contact's recorded
fleet IDs with surviving sea groups of its current sides and remove
duplicates. Do not add nearby ships or rewrite closed encounters.
This repair cannot identify which contact a ship belonged to if the
same ship was already recorded on two active sides for the same owner.

The server also tests closest approach between water vertices. Use linear
motion in longitude and latitude along the shorter wrapped arc. For a
180-degree tie retain the sign of the directed link. Minimize squared
relative distance for both groups at the same instant on their current
legs. A stationary fleet has zero velocity. Only an interior minimum
within the elapsed interval can supplement the waypoint checks. Process
events in chronological order, then reconsider remaining courses after
a stop. A reinforcement must pass the existing arena check at the
projected point. A fleet engaged before arrival cannot complete a merge.

This is a Free Play approximation. The SDK checks sampled positions.
Closest approach can occur later than the first instant within range.
A tangential encounter already separating when hostilities begin can
escape detection. Ordinary sailing still publishes map positions at
vertices. Only combatants keep the intermediate coordinates. Reconstruct
motion from the saved leg and remaining time. Measure a passage backwards
from a fixed arrival to preserve coordinates across scheduler splits.
Only the relative phase between legs is normalized to 12 decimal places
in days. Coordinates and the route clock retain full precision. Sharing region zero never establishes
membership. Compare timings and multi-country outcomes with observed play.
See `tests/test_fleet_contact.py` and `tests/production_naval.py`.

## Merge at a meeting point

The Earth menu's Merge (101128) excludes the right-clicked group from
the selected sources. The client supplies the receiving group ID and
leaves the destination region empty. The server requires a different,
stationary, deployed group under the same authority and in the same domain. It derives the
region and coordinates from that group and retains them through readiness,
travel and saves. A new order, cancellation, combat or retreat clears
the old intent. Even a local meeting needs a connected path.

Resolve arrivals in ascending group ID order. At the saved location
the first eligible friendly group in ID order receives the roster if
the squared coordinate distance is below 0.0001. Require the same region
to avoid crossing borders. Recheck live ownership and roster eligibility for that domain.
Without a receiver, the arriving group stays ready there. The target
cannot redirect an order by moving away. A successful transfer removes
the empty group and counts unit records on the receiving group.

See SDK Client/Source/sp2_background_earth.cpp lines 420–422, 3851–3895
and 8159–8185, Server/Source/sp2_unit_mover.cpp lines 53, 625–629,
875–885 and 1185–1246, and includes/common_lib/sp2_constants.h line 602.
The local final leg takes one game day on land or four at sea.
Same-design stack consolidation remains open. The available sp2_unit.h declares
CanMergeWith without its full predicate. Preserve distinct IDs, training,
HP, quantities and references when changing group membership.

## Land attack and declaration

The inspected country and non-neutral countries join the player's marker
projection. The command source must still belong to the authenticated
player. See SDK sp2_data_control_layer.cpp lines 199–212 and 563–654,
sp2_background_earth.cpp lines 3851–3895 and 8140–8157 and
sp2_unit_mover.cpp lines 1581–1617.

Attack (101127) takes an opposing group as its target. A neutral Move
requires Yes in Unit_Attack_Confirm_Window. Keep the issuing player,
source IDs, region and intended military controller fixed while it is
open. No discards the orders locally. For an explicit attack the server
derives the endpoint from the target marker. For a confirmed region move
it uses the normal regional endpoint. The server rejects a stale target,
unavailable roster, water, missing route or conflicting alliance or access.
The two principals start the war. [Foreign defensive decisions](06_ai_and_events.md#defensive-participation)
can add volunteers. A direct declaration withdraws the attacker from
shared active alliances through the treaty handler. Only new opponent
pairs immediately receive −100 in current and expected relations
(`sp2_data_control_layer.cpp` lines 1811–1854). The map retains the
explicit ally and access guards.
Rejection rolls back any declaration, defensive commitments and flags
within the source group's atomic command. Further orders in the same
conflict reuse the war. Peace or a third military controller interrupts
an active attack. A contested arrival creates or reinforces an arena.

### Contact and military control

Validate movement against the controllers at the start of a stop. Stage
all arrivals and departures before checking for contact. Simultaneous
home reinforcements can contest an entry. A departing group cannot defend
the region it already left. An interrupted march loses the remaining
route, including pending rendezvous. In one region, prefer the local
controller as defender, then a stationary group and then lower group IDs.
Use the existing arena side rules for accompanying forces. Rejected
arrivals stop at their previous position. Resolve uncontested merges and
settle control once per region, without intermediate captures or news.

SDK 1.5.7 `sp2_unit_mover.cpp` lines 315–319 places the arena at the
midpoint of the first two groups. At contact, record the selected pair's
midpoint in the arena's existing longitude and latitude fields when both
positions are valid. Use the shorter longitude arc across the date line.
Keep this point through reinforcement, losses, withdrawal and reload.
Only sea encounters use this point for reinforcement eligibility.

SDK 1.5.7 `sp2_unit_mover.cpp` lines 913–1110 checks contact and both
ends of a move. `sp2_data_control_layer.cpp` lines 142–197 distinguishes
the force seeking control from the political owner. A hostile presence
blocks a transfer. Against a hostile political owner the incoming force
can occupy the region. Defeating a hostile occupier on non-hostile land
restores the political owner. When a force leaves occupied territory,
recheck the political owner's claim. Empty territory alone cannot change
hands. A remaining local or other non-hostile group can support recovery
if the political owner is at war with the occupier. Consensual treaty
liberation has separate conditions.

The outcome names the winning principal. Decide control separately from
the surviving groups after withdrawals and losses. In
`sp2_military_event_handler.cpp` lines 46–65 the comparison threshold
is assigned to itself. The last positive group in ascending ID order
therefore supplies the candidate. Free Play restricts this choice to the
winning side and uses positive surviving quantity as a proxy for a group
with value. Other hostile groups can block transfer. Tactical scenarios
without a diplomatic world retain their direct attacker victory rule.

The simulator groups contact by region. The SDK also checks coordinate
proximity across a controller's territory. Cross-border engagement range,
the executable's ordering of simultaneous contacts and the exact group
valuation remain unverified. See `tests/test_field_contact.py` and
`tests/production_relief.py`.

### Combat data and cadence

The Free Play provider loads the 200 characteristic records and both
20×20 efficiency matrices from the player's installation. Reject sparse
levels, nonfinite values or malformed matrix dimensions in this path.
Older checkpoints retain their own lookup data. Without detailed tables
the earlier aggregate model remains in use.

The SDK shares a movement clock per country and unit type. Use the
unweighted mean speed of the type's surviving records with a nonzero
speed level. See sp2_combat_arena.cpp lines 450–591 and 711–749.
One military update resolves one round, normally daily with additional
splits at scheduler boundaries. The half-hour threshold governs movement
eligibility only. Firing cadence and battle duration remain approximate.
Persist arena positions, HP, ammunition and rearming times even for a
first participant beyond the first 100 roster rows. Remove destroyed
records and now-empty combat groups. Recount affected groups and retire
stale training and sale references.

## War participation and peace

SDK 1.5.7 `sp2_background_earth.cpp` lines 8104–8112 and
`sp2_treaties_detailed_window.cpp` lines 148–185, 538–553 and 786–799
establish a separate confirmation and the two sides. Execution declares
war against the first country on B (`sp2_data_control_layer.cpp` lines
3992–3995). The distributed header declares `ShouldBeActive` and
`SideBCanLeave` without their implementations. Immediate execution after
explicit player confirmation is a Free Play choice for one attacker and
one defender. It uses the same authoritative declaration as a land attack.
An older generic treaty invitation cannot trigger it. Multi-attacker
recruitment before declaration remains unverified.

The original War_List_Window shows Join for an outside country and its
Peace and War toggles for participants (`sp2_war_list_window.cpp` lines
124–149 and 912–942). A participant cannot switch sides. Joining keeps
both principals. Attacking entrants leave alliances with their opponents
before entry. Both sides set the current and expected bilateral
relations with new enemies to −100. Defensive entry suppresses the wider
penalty. See `JoinAWar` lines 1594–1636 and `DeclareWar` lines 1794–1851.
See also [scheduled participation and passage](06_ai_and_events.md#defensive-participation).

### Third-country response to war

The SDK calls `LoseRelationsWarDeclaration` for each initiating country
against the principal target before inviting defensive volunteers. An
offensive entrant faces a separate reaction for each new opponent in
country ID order. An existing hostile pair incurs no second charge.
The SDK references are `sp2_data_control_layer.cpp` lines 1594–1636,
1667–1692, 1794–1812 and 4859–4950, and `sp2_data_access_layer.cpp`
lines 813–842 for bounds and symmetry.

Each active observer outside the offensive coalition uses the current
pre-declaration relations with both sides. Active alliances with the
defender increase its weight. The observer's leader party ideology,
both economic ranks, shared politically controlled geographic groups
and the current aggression option determine the change. Positive and
distant responses are attenuated. Arithmetic uses single precision.
Only the current relation with the attacker changes, bounded to
[-100, 100]. The subsequent direct hostility update still affects
both current and expected relations. A failed order restores both tables
and the pre-order grants.

The imported leader ID distinguishes one party even where several
parties carry the in-power flag. Missing or ambiguous evidence leaves
that observer's score untouched. No ideology is inferred for country 194
in the installed day-zero world. This is a compatibility limit. The
matrix compares with a scalar reading of the SDK, and independent
original-game replay evidence is still needed.

New wars store attacker opposition to peace and defender consent in
`sp2_wars`. Only each principal may change its own position. An unknown
legacy position stays undecided until explicitly set. Two affirmative
positions close the war. A pair that remains opposed in another active war
stays hostile. For pairs leaving combat, the local arena attacker withdraws,
even when that country was defending in the wider war. The withdrawal uses
the existing local group displacement, preserves participants and losses,
and grants no territory. Other attacking countries can keep fighting.
An attacker making peace with one of several local defenders leaves
the whole arena. Its separate wars with the other defenders stay active.
See `sp2_data_control_layer.cpp` lines 1678–1779 and 1967–1993.
Settled war rows are retained inactive for stable identifiers.

At settlement, cancel land attacks and naval interceptions for each
pair that ceased to be hostile, in both directions. A group preparing
to leave stays parked. A moving group stops ready at its current position.
Clear the target coordinates and remaining route in the same transaction
as the war update so a declaration before the next tick cannot revive
the order. Keep ordinary travel and attacks against other enemies intact.
The movement check still guards restored routes. Immediate cancellation
is a local consistency rule. Its exact timing in the reference game has
not been verified.

### Public war reports

Publication is part of the military transaction. Each initial attacker
announces the declaration against the principal defender. A later
attacker announces only newly hostile pairs. Defensive entry carries
no public declaration. A ceasefire between the two principals is public
only after their last opposing war ends. Private peace offers, refusals
and withdrawals stay out of the public history. SDK 1.5.7 references
include sp2_data_control_layer.cpp lines 1602–1628, 1675, 1759–1776,
1801–1845 and 1922–1938.

The bounded `sp2_war_events` history contains a stable sequence,
war ID, country pair, event kind, minute and optional capital position.
Manual orders use the displayed minute. Autonomous reviews use the
committed boundary. A legacy war without news stays unreported until
a new event occurs. [Event_Log](native_client.md#public-event-log)
uses the military filter for both types. The SDK looks up the category
at runtime. This mapping remains a presentation assumption.

### Managed peace positions

Record the declaration minute including pending clock credit. Old rows
without an observed start keep their manual positions. With foreign
management enabled, an active foreign principal needs a matching
controller and country grant. A newly observed military takeover of
the defending principal's territory by the attacking principal revokes
the managed defender's consent at settlement, even between turns
(`sp2_data_control_layer.cpp` lines 4391–4402). Otherwise use the scheduled
turn for elapsed time and the seed. Evaluate after military settlement
in the batch. Compute changes from one snapshot, withdraw old consent
before applying new offers, then submit each through the same atomic
military handler as War_List_Window. Participants see foreign position
changes in the bounded response history. Reading a notice has no effect
on the war. A private response does not reproduce global ceasefire news.

SDK 1.5.7 `sp2_ai.cpp` lines 59–70, 405–495 and 627–747 distinguish
offensive and defensive principals. After more than 1,825 elapsed days,
both seek peace. This never changes a human principal's position.

- A defender seeks peace if the combined field value of all defenders
  is at most one or the attackers exceed it by a factor strictly greater
  than 100. Include air, ground and infantry. Otherwise resist while any
  attacking member holds a political region of the principal defender.
- An attacker continues for the first 31 days. Then combine normalized
  strength, budget and expected government stability with weights 0.5,
  0.3 and 0.2. In managed Free Play compare the total unit value
  of the actual attacking and defending sides. Joining or leaving that
  conflict matters. Relations with unrelated countries do not change
  the balance of forces. This is an OpenPower policy choice. The budget
  uses current annual revenue and expenses. See
  `sp2_enemies_no_military.cpp` lines 13–39, `sp2_constants.h` line 785,
  `sp2_have_money.cpp` lines 13–32, `sp2_government_stability.cpp` lines
  13–18 and `sp2_ai.cpp` lines 170–173. A draw above the score seeks peace.

The SDK exposes only the GQuick interface in `golem_random.h` lines
44–59. Use a fresh module SeededRandomSource keyed by scheduled minute,
war ID and attacking principal. The draw is independent of the score,
combat and economic streams. Zero budget coverage can lower the score
without forcing every decision to reuse the same draw. Valuation uses quantities and design
prices. Exact GQuick draws, original unit valuation, AI review cadence
and executable parity remain unverified. Missing required observations
leave the current opinion unchanged. See `tests/test_war_positions.py`
and `tests/production_peace.py`.

## Player reserve deployment on the map

The player may drag a reserve row onto the globe. Use the nearest graph
vertex within the picked land region for infantry, ground, air and
[strategic reserves](#strategic-reserve-deployment).
For ships use the nearest water vertex. The server validates the unit,
owner, reserve, course status, branch, region and node. It derives both
positions and the deadline. Each accepted order removes its own sale
listing. The capital button remains unavailable to naval units.

When the capital is a region ID with its high bit set, resolve that
region's first graph vertex in ascending node index order. This uses
`GUnitMover::RegionLocation` as an approximation for the unavailable
regional branch of `CapitalPosition`. Multiple vertices can represent
one region. Reject a missing, negative or tied first index and invalid
coordinates. A legacy region table without indices must have exactly one
matching row. A city ID still requires a unique city record. The bare
high bit has no location. Reject missing or ambiguous coordinates and
any capital outside joint political and military control. The existing
capital action can set a regional capital in a country without cities.

The SDK exposes the client call to `IsDeployGroupAtPositionPossible` in
`sp2_unit_ground_deployment_window.cpp` lines 589–607. Its implementation
is absent. We require political and military control of the home region
or of a home coast associated with the water node. On import, keep the
shortest outgoing land-to-water connection per region, resolving ties
in file order, following `sp2_unit_mover.cpp` lines 2585–2614. Keep these
links out of routing. Older saves receive coastal metadata only if the
installed graph matches the stored graph.

For conventional groups keep the node through save and restore.
At arrival recheck control and
the stored position. Return an invalid deployment to reserve. A ship can
join a matching stationary friendly fleet outside combat or become a new
fleet. The source's automatic missile provisioning for ballistic missile
submarines remains unverified and is omitted.

## Managed reserve deployment

An enabled foreign administration reviews its unlisted equipment after
military settlement and before field defense. Use the existing country
schedule and a fresh v7 market inventory. Recheck the explicit grant,
human exclusion, active country, due turn, current reserve, category,
training, sale status and control of the capital in the authoritative
`mobilize_reserve` transaction. The only order parameter is a unit ID.

A scheduled primary belligerent may recall a listed unit when the
existing war review returns a decision to keep fighting. Include an
unchanged fighting decision in this internal check without generating
a second peace command. See `sp2_ai.cpp` lines 639–730 and 2055–2068.
Recheck at dispatch. Remove a listing only as part of a successful
deployment. This retains the listing if destination or training checks
fail. Imported wars without a declaration clock cannot trigger recall.

SDK 1.5.7 `sp2_ai.cpp` lines 750–757 and 1362–1572 call for deploying
available units during war and peace. For infantry, ground and air units
choose a region under both military and political control. Use its first
graph vertex as in `sp2_unit_mover.cpp` lines 2259–2263. With ten or more
field groups prefer a stationary home formation with the fewest units of
that type. Resolve ties by group ID. The regional draw uses the product of
unit and country IDs with the module's independent seeded generator. The
SDK does not provide the implementation of GQuick. This deliberately
restricts sites to home territory.

Naval reserves use the same schedule and sale rules. Require at least
one verified coastal site. The SDK enumerates regions under military
control in ascending order (`sp2_data_control_layer.cpp` lines 5919–5931).
We additionally require political control, as for manual map placement.
Preserve separate entries for regions sharing a water vertex. Choose
one with the independent per-unit draw.

At five naval groups prefer reinforcing the fleet with the fewest units
of the requested type, then the smallest group ID (`sp2_ai.cpp` lines
1365 and 1412–1475). Count exclusively naval groups including ongoing
deployments. Only idle friendly fleets may receive new units. Without
a receiver, use the coastal draw. Persist the chosen fleet ID and its
position, since an imported fleet may sit between graph vertices. Check
the same fleet again at arrival. If it moved, became busy or unavailable,
or the country lost its last controlled coast, return the unit to the
permanent reserve. A reinforcement cannot move a receiving fleet.

Player capital and map orders and controller transfers share the same arrival
path. The delay follows `GUnitMover::DeployUnit`, one day plus distance
from the capital divided by 2,000 km per day. Use a spherical distance
with a 6,371 km mean radius. Check control again at arrival, return the
unit to reserve on loss and merge at a matching stationary position.
The land planner and settlement both require a unique receiving group
with a live, friendly overland roster and no queued departure. Recheck
this after travel. A parked group can already be preparing to leave.
If the destination is still controlled and no valid group is present,
the reinforcement becomes an independent ready group. An existing route
belongs to the group that received the movement order. SDK
`sp2_unit_mover.cpp` lines 2394–2449 request a merge at the destination.
Exact compatibility rules are unavailable, so the module uses the same
eligibility checks as its explicit overland merges.

A new deployment may follow on the next eligible review. Exact source
distance rounding and coordination of simultaneous orders remain open.

## Managed field defense

After movement, combat and peace orders settle, consider the scheduled
foreign countries still at war in ascending military rank and ID order.
The SDK 1.5.7 server rotates through military ranks on a wall clock
(`sp2_server.cpp` lines 538–566). Free Play uses the existing simulation
schedule so a save, pause or different render interval cannot change
which country receives a turn. Player advisers stay off.

The following rules follow `sp2_combat_planner.cpp` lines 41–106,
125–175, 185–237, 263–445, 468–519, 571–605 and 664–702.

* Rank home regions by population aged 15–65, multiplied by five for a
  neighboring home region on the land graph. Address home occupations,
  hostile groups and battles first. Then cover the top two home regions
  and threatened territory of allies or countries sharing an opponent.
  Allied relief receives a fivefold weight. Resolve ties by region ID.
* Price observed infantry, ground and air units by quantity times design
  cost. Ignore reserve, naval and undeployed groups. Protect troops in a
  battle, training, deployment, readiness change, withdrawal or movement.
  Count inbound support at its destination only. Leave a sufficiently
  defended objective alone when support exceeds 1.5 times enemy value.
* Score candidates equally by angular proximity and value relative to
  opposition, capped at one. Use the first opposing group in ID order for
  ranking and the nearest available marker of the hostile controller for
  the attack. Without contact use the route planner's observed city or
  region node. Break ties by group ID. Try the next group on refusal.
  Dispatch one group to an empty objective, or accumulate newly committed
  value until it exceeds 1.5 times opposition or candidates run out.
* Revalidate the country grant, group availability and military controller
  before sending a normal atomic movement order. A defense order may
  only name an existing opponent. The movement system handles readiness,
  transit, fighting and recapture. If a group cannot join either side of
  an encounter after departure, cancel its route at the previous stop.
  This avoids a group being marked as attacking without an arena.

A co-defender may need [negotiated passage](06_ai_and_events.md#passage-for-co-defenders)
to reach an occupied province. The server checks each waypoint again
during movement. Revocation before crossing stops entry. Relief of an
empty occupation restores military control to the political owner.

The value estimate, timing, deterministic ties and destination choices
need comparison with observed play. See `tests/test_field_defense.py`
and `tests/production_field_defense.py`.

### Managed land advances

After defensive assignments, idle groups of an initial attacker on its
scheduled turn can advance against the original primary defender.
A joint [foreign declaration](06_ai_and_events.md#foreign-declarations)
records `initial_attackers` before any later entries. Older and unilateral
records establish this direction only for the attacking principal. The direction comes
from an active dated declaration, with no outstanding attacker peace
request. The server checks this direction and current control again at
dispatch. The two sides of a coalition alone cannot establish permission
to advance. A missing date, defensive role or alliance entry supplies no
such permission. This planner cannot initiate a new war.

SDK 1.5.7 `sp2_data_control_layer.cpp` lines 1639–1681 and 1876 set the
initial offensive direction. `sp2_combat_planner.cpp` lines 238–249 and
603–662 place attacks after defense, check reachability and prioritize
population aged 15–65, tripled for a neighboring region. Ties use the
lower region ID. Home recovery already precedes advances. Historical
claims have no verified input. The current scope excludes politically
third-party regions and late coalition entries.

Each distinct departure vertex has its own directed reachability set.
Land access uses the current military controller. A different hostile
country cannot supply transit. Candidates share the existing score,
opponent markers, reinforcement limits, movement command, travel and
battle resolution. The coarse search filters groups before dispatch.
The server checks the exact city or marker and route independently.

### Managed crossings

The SDK planner calls `MoveHostilePossible` at line 630. Its implementation
is unavailable. The module uses the same directed shore graph and
[wartime support](#wartime-crossings) rules as manual movement. Search
land first. For missing origin and target pairs, evaluate the supporting
fleets and cargo values together before expanding the water graph. Keep
each group's start vertex and eligible destinations separate. Shore links
never supply a political border or a scoring bonus. A supporting fleet
cannot create movement rights through a neutral third country.

The scheduled planner handles home defense and allied aid before any
advance. It submits each accepted candidate through the existing military
command. That command rechecks current control, route and support, and
landfall uses the same live checks as a player order.

For managed orders, also check the country's existing fleet routes before
committing the land order. Estimate the time of each landing from the
group's remaining readiness and the route's land and water stops. Use
the last fleet stop strictly before that instant, including any exact
offshore or attack destination. A simultaneous move still contributes
the old position. Another qualified fleet may take over at a landing.
When all relevant fleets finish before the earliest possible landing,
screen the destinations together before planning individual routes.
If that limit only holds after mobilization, screen only parked groups
without readiness credit. Check the exact route for the others.

This forecast is an OpenPower decision rule. Use current hostile positions
without consulting their planned routes. Do not predict future battles,
new orders or the value of a group after a merge. Player orders keep
the live support checks at dispatch and arrival. The player may redirect
ships during the crossing.

Before assigning naval targets, inspect the current country's pending
wartime crossings in group ID order. Keep an idle supporting fleet in
place, preferring one already held for another crossing, then the lowest
eligible ID. This coordination policy is an OpenPower approximation.
Recompute from orders on each turn without adding a reservation to saves.
Already moving fleets keep their missions. Other countries still see
these ships as targets. Losing support can still stop the landing.
See [managed crossings](../history/free_play_readiness.md#managed-crossings).

#### Bringing a fleet into range

The SDK lists field assignments before naval assignments and gives
hostile fleets priority over coastal missions in `sp2_combat_planner.cpp`
lines 106 and 843–954. Free Play adds a fallback for an unused ship.
The SDK does not establish this fallback. A scheduled initial attacker
that sent no new advance can prepare one future crossing. Exclude forces
committed to home or allied defense, existing crossings, fleet responses
and coastal missions. Do not open another support mission while one is
in transit or a land group is crossing.

Consider controlled, uncontested coastal regions of the principal
defender in descending working-age population and then region ID order.
The designated coastal water vertex must be unique. Check directed
reachability for each remaining origin, then validate a water route for
the land group. Skip land-only routes and already available or inbound
support. Evaluate eligible ships at the proposed position using the
same distance, separation and value checks as at dispatch. Prefer the
nearest eligible ship, breaking ties by ID. The ordinary naval Move
path must succeed independently of the land route.

Only the controller can bind this order to a war. The server rechecks
the grant, scheduled turn, groups, opponent, region and water vertex.
The saved fleet uses the existing route and opponent fields and has
no attack or bombardment action on arrival. Peace cancels the passage
mission while leaving unrelated naval travel intact. During travel,
cancel the mission if the opponent no longer owns and controls any coast
served by the destination vertex. Arrival clears the opponent.
A later review must establish eligibility again before sending
any land group. The initial group is evidence of a possible crossing,
not a reservation. See the [installed replay](../history/free_play_readiness.md#distant-fleet-support).

`tests/test_land_objectives.py` covers permissions, island garrisons,
changing control, prior commitments and 100 generated directed graphs.
`tests/production_land_objectives.py` stages a Greek declaration against
Albania with no movement orders. It compares checkpoints before planning,
during mobilization, before crossing and during battle. The day-30
continuation covers eight occupied regions and four combat records.
Political ownership stays separate from military control.

### Managed fleet response

With foreign management enabled, a scheduled country already at war can
also assign deployed fleets. This uses the same military turn, country
grant and server command as a land response. No new timer, random draw
or persisted plan is required. The player remains outside the planner.

SDK 1.5.7 `Server/Source/sp2_combat_planner.cpp` lines 41–106 and
843–954 supply the ordering and matching rules.

* Consider parked, ready and fortified enemy fleets, highest group value
  first. Price surviving quantities at observed design cost. Equal values
  use owner ID then group ID. A moving target is ineligible.
* Count friendly fleets already sailing to the exact target coordinates.
  Include countries fighting a common enemy, excluding current opponents.
  For continuity the module counts committed water routes during readiness
  and assignments accepted earlier in this pass. This goes beyond the
  moving-only SDK check and prevents duplicate orders while mobilizing.
* Assign the nearest idle fleet by great-circle distance. Resolve ties
  by group ID. Stop when combined value reaches the target value. Failed
  routes do not count. A committed fleet cannot replace its order.
* The server rechecks the scheduled turn, principal, source availability,
  opponent, target status and original coordinates. A changed or missing
  target cannot trigger a declaration. Once accepted, a route follows
  the same [contact rules](#fleet-contact) as a player's order.

Movement and losses remain subject to the existing model. No comparison
with original fleet decisions has been performed. When no stationary
enemy fleet is available, the planner checks coastal objectives.
See `tests/test_fleet_planner.py` and `tests/production_naval.py`.

## Offshore orders

The existing globe menu uses **Bombard region** (102095). The client
uses eligible selected fleets, falling back to all capable friendly
fleets if none of the selection qualifies. Each fleet has its own
receipt. A player order can start a war. Rejection of the route rolls
back a new declaration. See SDK 1.5.7 `sp2_background_earth.cpp`
7966–7971 and 8777–8794, client `sp2_data_control_layer.cpp` 2201–2245
and server `sp2_data_control_layer.cpp` 8076–8144.

Fresh worlds read the installation's `data/military/bombard.bin`
(loose or in `sp2.glm`). The installed sample has 1,380 points for
1,061 regions. Saves carry these points. A legacy world without the
table has no coastal orders. The server requires a live destroyer or
carrier in a deployed fleet and matching political and military control
of the target. It chooses the closest listed position in file order for
ties. The SDK calls a random picker whose implementation is unavailable.
Only the server may set the water route, arrival position and clock.

The first stationary mission arms a daily timer. Each pass shares one
modifier across fleets, processed by group ID. The server rechecks
hostility, ownership, ship eligibility and position. Cancellation, peace
or loss of the target ends the order. Regional production and infrastructure
changes feed the country aggregates. Ready and Fortified use the status
indices from `sp2_constants.h` 554–560. See `sp2_unit_mover.cpp` 2994–3177.

Foreign management uses `sp2_combat_planner.cpp` 802–899 as a reference.
A scheduled initial attacker in a dated active war may choose the
primary defender's coast while the principal is not seeking peace.
The planner orders by descending regional population, breaking ties by
country and region ID. An existing mission reserves its region across
reviews. Foreign planners cannot declare war through this fallback.
See `tests/test_offshore_orders.py`, `tests/production_offshore.py`
and `tests/native_offshore.py`.

## Battle orders

Read the installed Combat_Overview/BattleOverview.xml and resolve strategy
names from the local string table. Persist strategy definitions and scene
coordinates with the world. Missing metadata on legacy saves does not
authorize a substitute strategy. Select the globe marker to bind Battle_Window
to the exact arena. A region alone must identify a unique active battle
when the player has several. Two naval encounters can both use region zero.
The More button in Military_Window shows the player's complete unit list.
Deployment uses its own button (Client/Source/sp2_military_window.cpp,
lines 148–158 and 260–268). The tactical strip mirrors the arena
for attackers. The overview meter uses the surviving allied share of total
equipment value. See Client/Source/sp2_battle_overview_window.cpp lines
273–349, 920–1052, 1085–1093 and 1458–1493.

The server resolves battle_strategy from the controlled country, arena ID,
and installed strategy ID. Manual posture also requires a surviving type.
No group destination is accepted. A new order before exit can cancel
withdrawal. Only completed combat updates advance formations and apply
damage. All surviving types must reach the country's own edge before its
participating groups leave. Clear their route and apply the SDK's local
coordinate displacement. Keep the current region until subsequent travel.
No command advances another arena. See Server/Source/sp2_military_event_handler.cpp
lines 187–208, sp2_combat_arena.cpp lines 1193–1240 and
sp2_data_control_layer.cpp lines 6172–6195. The older retreat_group action
is restricted to abstract fixtures without detailed combat or a route graph.

While moving toward the home edge, clamp a positive step that falls
short by at most one floating-point spacing at the arena width to the
exact boundary. A return trip of three equal steps previously left
8.88 × 10⁻¹⁶ units of travel and delayed exit by an entire combat day.
Stationary units receive no extra movement. See also
[foreign battle withdrawal](06_ai_and_events.md#foreign-battle-withdrawal).

Keep the list of countries that participated on each side separate from
the remaining combatants. At damage application, attribute the quantity
removed to the design's unit category. Persist losses in infantry, ground,
air and naval order. Battle_Summary_Window shows the defender as side A
and the attacker as side B, even when the player attacked. See SDK
sp2_battle_summary_window.cpp lines 106–185. If the four counts do not
reconcile with the side total or historical counters are unavailable, show
dashes rather than claiming zero losses. No missing category is inferred.

## Player design rules

SDK 1.5.7 `sp2_create_design_window.cpp` lines 113–120, 240–563,
588–603, 679–718, 822–924 and 1102–1133 govern the player editor.
The local interactive command validates the session principal and actor,
the exact allowed fields, the type definition, the name, all twelve
levels and current research again. Use integers from zero through the
floored observed ceiling. Reject unsupported characteristics above zero.
An incomplete or ambiguous research observation grants no levels.
The infantry type is shared. Type 20 requires the world option and its
production also requires completed nuclear research.

A complete gun group needs range, precision and damage. A complete
missile group needs range, precision, damage and payload. Each required
level must be positive. Types 2–19 require speed, sensors and armor.
Types 7–19 also require countermeasures. Only types 7, 10–12, 17 and
18 allow optional stealth.

| Type ID | Additional characteristics |
| --- | --- |
| 2, 5, 6, 8 | Guns |
| 3, 13–16 | At least one complete group, guns or missiles |
| 4, 9, 12, 17, 18 | Missiles |
| 7, 10, 11 | Both groups |
| 19 | Missile range and payload |
| 20 | Missile range, precision and damage only |

Creation registers a new design without charging the treasury or
placing a production request. A model may share its name with an
earlier one. Production and delivery use the assigned identifier.
[Foreign administration](06_ai_and_events.md#wartime-equipment-orders)
uses a separate SDK selection rule. Both paths share research validation,
registration and the per-type REAL32 price contract.

## Used equipment

The used market excludes hostile sellers and active weapon embargoes
from seller to buyer. See SDK Client/Source/sp2_used_unit_window.cpp
lines 144–160 and Server/Source/sp2_data_control_layer.cpp lines 2163–2244.
Check again when executing a purchase, even after a successful listing
selection. A partial purchase preserves the seller's unpurchased quantity
and transfers the purchase to the buyer's existing reserve. The local
day-zero roster does not expose HP or ammunition for every unit. No
invented values are persisted for absent fields.

- **SDK Reference**: `Server/Source/sp2_combat_arena.cpp`, `Server/Source/sp2_unit_mover.cpp` (`PerformOffShoreBombardment`), `Server/Source/sp2_data_control_layer.cpp` (`IterateBudgetUnitUpkeep`, `MissileRearmingDelay`, `BombardmentAttackSumCharacteristics`, `BombardmentDefendSumCharacteristics`), `includes/common_lib/sp2_constants.h`, `sp2_combat_planner.h`, `sp2_covert_actions_ehe.h`.
- **Source Tables & BYOD Combat Data**:
  - `DATABASE.GDB`: `UNITS` (9,362), `UNIT_GROUPS` (1,594), `GROUP_UNIT` (9,362), `DESIGN` (1,022), `DESIGN_FORMAT` (4,024), `MISSILE` (4,416), `SELLING_UNITS` (540), `RESEARCH` (194 × 101), `COV_OPS_CELL` (846).
  - `data/military/unit_types.xml` -> `sp2_unit_type_defs.parquet` (20 unit types: HP, category, gun/missile fire rates, missile rearming delay).
  - `data/military/types_characteristics.xml` -> `sp2_unit_type_characteristics.parquet` (200 rows = 20 types × 10 levels: speed, sensors, gun/missile range/precision/damage, missile payload, stealth, countermeasures, armor).
  - `data/military/efficiency.dat` (loose or read-only from `sp2.glm`) -> `sp2_combat_efficiency.parquet` (400 rows = 20×20 gun and missile efficiency matrices).
  - `data/config/common.xml` -> `sp2_production_table.parquet` (20 unit types: `TimeBeforeProduction`, `UnitsPerDay`), `sp2_research_config.parquet` (10 levels: `100..12800` days), `sp2_common_config.parquet` (`InfantryValue=5000`, `SellingUnitCostRatio=1.25`, `AMDS_RESEARCH_COST=30B`, `AMDS_RESEARCH_TIME=730d`, `NormalResearchBudget=600M`).
- **Verified Production, Research, Design & Marketplace (`sp2_research_and_design.py`, `sp2_production_and_market.py`)**:
  - **Research**: `GResearchInformation::ComputeProgression` (`speed_ratio = max(0.05, log10((budget/600M + 0.1) * 0.08) + 2.12)`, integer-level clamp per update, max 10), `ResearchPartnership` (`+1%` of partner research spending), `AMDS` (`$30B` cost, `dt / 730d`).
  - **Custom Design** uses the observed type and per-characteristic floored research ceilings. New designs share the v7 importer’s type-specific REAL32 price calculation and preserve both type identifiers and the legacy countermeasures byte. Existing catalogue prices remain unchanged. The [foreign procurement policy](06_ai_and_events.md#wartime-equipment-orders) adds the SDK’s full-branch unlock check before commissioning a model.
  - **Production Queue (`GUnitProductor`)**: Capacity `log10(GDP / 1e9) + (-1 + 3 * infra)`, `CountryMilitaryProduction = GDP * 0.002 * econ_health`, foreign order markup `SellingUnitCostRatio = 1.25`, tech bonus `min(country_tech / design_tech, 5.0)`, `90%` cancellation refund (`c_fProductionRefundRate`), infantry `population_15_65` deduction/restoration, deployment as Recruit (`0`).
  - **Training & Used-Unit Marketplace**: `TrainUnits` Recruit→Regular→Veteran→Elite queue; `SellUnit` toggle + `BuyUnit` (`c_fUsedUnitsRebates = 0.75`, hostility & weapon trade embargo checks, partial-quantity splits, monetary & valuation sync).
- **Verified Abstract Nuclear Gameplay & AMDS (`sp2_nuclear.py`)**:
  - **Research**: `StartNuclearResearch` (`$25B`, `-55` global relations, `nuclear_ready = 0 -> 1` over `1095d`); `StartAMDSResearch` (`$30B`, `-35` global relations, `amds_level = 1e-9 -> 1` over `730d`).
  - **Launch & AMDS**: `LaunchNuclearAttack` requires `nuclear_ready >= 1.0`, declares war, applies attacker approval `-0.5`, target stability `-1.0`, first-user `-40` global relations (`sp2_last_country_that_nuked`), removes missile from `sp2_missiles`, and resolves two-stage abstract AMDS interception (`60%` long-range at 75% flight, `50%` short-range at 87.5% flight from `sp2_cfg_server.xml`).
  - **Impact (`IterateNukes`)**: Non-intercepted missiles persist in `sp2_launched_nukes` until `hit_day <= cur_day`, applying exact SDK `infrastructure *= 0.9` plus abstract regional population/resource/unit casualties (compiled `common_lib` circle-intersection helpers are documented as unavailable).
- [Interactive covert operations](#interactive-covert-operations) cover imported cells, player orders, timed transitions and outcomes.
- **Verified Combat Model (`sp2_combat_tables.py`, `sp2_combat.py`, `sp2_bombardment.py`)**:
  - **Arena 1D Positioning**: `c_iBattleArenaSize = 100`, Attacker starts at `100.0` (moves toward `0.0`), Defender at `0.0` (moves toward `100.0`), 30-minute minimum movement interval (`0.5 / 24.0` days), `CoveredDistance = 10.0 * (atan(0.001 * speed) * 21.0 + 0.4) / 4.0 * dt_days`, non-air units clamped to furthest enemy frontline.
  - **Target Selection & Stealth**: `TargetScore` checks gun/missile efficiency (`WILL_NEVER_HIT = -2`), weapon range & speed (`CANT_HIT_FOR_NOW = -1`), D20 stealth roll (`roll >= 95` always visible, `roll <= 5` always hidden, else `roll < atk_sensors*mod - def_stealth*mod - (int(def_speed*mod) - atk_sensors_lvl)*5`), and selects weapon by `(range / max(0.1, dist)) * eff`.
  - **Missile Payload & Rearming**: `MissileRearmingDelay = 0.1 * (atan(0.002 * raw_delay) * 300.0 + 5.0)` days.
  - **Casualties & Coalition Joining**: `OnUnitsHit` ceiling division `new_qty = (new_hp + unit_hp - 1) // unit_hp`; `ComputeCombatSide` coalition/alliance/hostility joining with naval/land arena separation.
  - **Offshore Bombardment**: Requires Destroyer (`16`) or Aircraft Carrier (`19`); daily cadence (`1.0d`); `global_mod = max(1, dt) * (rand + 0.2)`; applies HP damage `max(1, int(max(atk_score - def_score, 1) * global_mod))` to a random hostile group plus `-1% * global_mod` to regional infrastructure and a random regional resource production.
- **Evidence Boundary**:
  - `SP2::GUnit::HitCheck`, `Damage`, `DamageReductionRatio`, and `FiringDelay` reside in compiled `common_lib.lib` (not shipped as `.cpp` in SDK 1.5.7). OpenPower-SP2 implements documented, attribute-grounded precision-vs-countermeasures hit checks and bounded armor reduction pending a war/combat `.gss` reference capture.
- **Dependencies**: Spec 01, Spec 03, Spec 04, `region.graph` navigation.
- **Verification**: `40` `OpenPower-SP2` tests passing (`test_sp2_combat_fidelity.py`, `test_sp2_combat_and_movement.py`, `test_sp2_military.py`, `test_sp2_world_integration.py`, `test_sp2_provenance_guard.py`).

## Procurement from another country

The version 7 country reader retains the acceptance flag between military
manpower and nuclear readiness. The original field is documented in
`sp2_country_data_holder.cpp` at lines 1833 and 2084. Missing consent in an
older checkpoint leaves foreign procurement unavailable. Starting a new
world reads the source policy. The producer can change its own policy
through `togAcceptForeign`. Refusing orders has no effect on imports.

The buyer remains the authenticated actor and destination. For
`build_units`, a positive target other than the actor identifies the
producer. Recheck the offer at execution using the current snapshot.
Require a willing, active producer and an active buyer, each with one
treasury. They must share active side A of an alliance or weapon-trade
agreement. Exclude suspended members, active enemies and sellers imposing
an arms embargo on the buyer. The last restriction preserves the existing
module's directional weapons policy. The SDK supplier query itself uses
allies and weapons agreements (`sp2_data_control_layer.cpp` 7856–7886).
A later policy or treaty change affects new orders. No automatic reversal
of existing contracts was established in the production loop.

In `Unit_Production_Window`, `cboCountry` switches the producer. The
supplier catalogue admits its own and shared conventional designs.
Infantry and nuclear production stay domestic. The foreign quote uses
normal speed and high priority, with at most one million units. See
`sp2_unit_production_window.cpp` 284–307 and 606–645. The displayed total
and settlement use the same selling multiplier from the installed
configuration. The buyer pays up front and the producer receives only the
markup. Either party can cancel. Refund 90% of the remaining base cost to
the buyer. Reverse the unshipped markup only on producer cancellation.
These rules follow executable branches at lines 2297–2310 and 2517–2568
of `sp2_data_control_layer.cpp`. Cancellation checks the original parties
even if access has expired.

The server also admits normal priority at normal speed for a
[managed wartime order](06_ai_and_events.md#wartime-equipment-orders).
The foreign grant is resolved from the current controller registry.
There is no client override. SDK 1.5.7 `sp2_ai.cpp` line 2046 uses this
priority for the administration. The player quote remains high priority.

The production footer displays the fraction of the inspected country's
capacity left after the last allocation. The server records it per builder
in `sp2_production_remaining`, including the update that shipped the last
unit. A subsequent idle update frees capacity. A country with no production
points shows 0%, and missing source data leaves the meter blank. Selecting
a foreign design leaves the domestic capacity display unchanged.
See SDK `sp2_unit_productor.cpp` lines 283–287 and 597 and
`sp2_unit_production_window.cpp` lines 99–102 and 1200–1203.
The three GML fields are `frmRight/frmProduction/lblUnitName` (102345),
`txtValue` and `frmCapacity`. The Build tooltip retains command feedback.

Use the actual producer's GDP and infrastructure for each allocation,
including zero values. The forecast and foreign production review use
the same inputs. SDK `sp2_unit_productor.cpp` lines 109–125 allow a
high-GDP producer to keep some capacity even with zero infrastructure.
When a producer loses capacity, requests keep aging in order without
accruing output. Preserve fractional progress, shipments and payment.
Recompute on the next update and resume if production points are
available. If the producer is absent, ambiguous or lacks valid inputs,
leave its capacity unknown and allocate no points. This last rule is
local validation for incomplete worlds.

For each producer, exports precede domestic orders in acceptance order.
Domestic orders follow descending priority and preserve ties
(`sp2_unit_productor.cpp` 407–461). The existing `lstUnitProductionItem`
row owns the priority dropdown. Only the producer can change priority
or hold the order. An importer can cancel its own order and see the
current priority. As in `ChangeUnitProductionPriority` (server lines
2482–2501), a priority change re-inserts the original request without
adjusting funds, manpower or progress. Held orders consume no points.
Setup age continues to advance. The 50-row build limit counts both
incoming and outgoing contracts once for the ordering player, following
`sp2_unit_production_window.cpp` 37, 565 and 877.

The persisted last request ID protects
replacement orders from delayed cancellations. Completed units enter
the destination's reserve. The draft and queue estimate whole days until delivery of the entire
order. Insert the draft using the server's priority and FIFO rule. Read
all competing orders at that factory, including exports to other buyers.
Only the player's rows are displayed. Project from the current setup age,
accumulated output, speed, technology bonus and capacity. Advance between
setup and completion boundaries. Points return on the next day. The
existing row shows shipped versus requested units, setup progress followed
by delivery progress, and N/A for a held order or unavailable estimate.

This independent forecast differs from the simpler client estimate in
`GUnitProductionWindow::CalculateETA`. Changing capacity, a new order or
a fractional military interval may change the remaining time.
The existing domestic rush price curve remains an approximation.

## Initial cell training

The existing creation window opens with an empty name, the controlled
country and Recruit selected. The player chooses a name, destination
and one of four grades. Only confirmation sends a command. The server
uses the exact training enum, validates the destination and charges the
owner once. A grade cannot be applied to an existing cell through the
creation field. Direct commands without a grade still select Recruit.

| Grade | Experience | Setup | Annual upkeep | Quoted months | Simulation days |
| --- | ---: | ---: | ---: | ---: | ---: |
| Recruit | 0 | 100,000,000 | 7,500,000 | 1 | 30 |
| Regular | 1,000 | 102,000,000 | 10,000,000 | 2 | 60 |
| Veteran | 2,500 | 110,000,000 | 40,000,000 | 4 | 120 |
| Elite | 10,000 | 200,000,000 | 100,000,000 | 8 | 240 |

The public SDK 1.5.7 method `GDALInterface::CovertActionCellSetupCost`
returned the setup amounts above for the four training enums in two
isolated local calls per grade. The x86 test linked the public member
from the installed SDK library. Unused host dependencies remained
unresolved. The test only observed the quote. Actual collection time
in the original game remains unverified. The charge includes the
premium of the selected grade alone. Upkeep uses the existing roster
calculation, including the Recruit multiplier from `sp2_constants.h`
lines 642–653. The original creation preview uses the base amount for
Recruit instead. The module shows the amount charged by its ledger.

The original manual (pages 47 and 50) describes longer setup for higher
grades. The creation dialog selects the month constants in
`sp2_constants.h` lines 662–665. Our fixed 30-day conversion follows
the examples at lines 981–989 and remains an approximation until an
independent timed capture. This supersedes the single creation duration
from `sp2_covert_actions_cell.h` line 22 for new orders. Each new row
stores its starting duration beside the remaining days. Existing saves
keep their countdown and use the original 60-day progress scale when
the new field is absent or null. Only active cells at home contribute
to defense. Upgrading a cell after creation remains a separate order.

See [creation verification](../history/free_play_readiness.md#initial-cell-training).

## Mission news

The mission transaction publishes separate records for the executing
player, recipients and Event_Log. SDK 1.5.7 Server/Source/sp2_data_control_layer.cpp
lines 6234–6239, 6364–6430 and 6711–6770 establish the visibility rules.
Successful espionage without an attributed country is silent outside the
source's report. For failures the public event names the source. For
successes it names only the country blamed, if any. The target supplies
the flag and saved capital position. Public records omit cell identity,
capture and branch details.

The controller's own receipts keep their existing 100-entry buffer.
Separate histories retain 50 public mission records and 50 incoming
letters for the controlled country. Recipient letters never evict the
source results used by grouped orders. The political filter is a local
choice pending evidence of the installed news categories. The engine
stores both histories in the ordinary checkpoint globals. Follow
[mission mail](native_client.md#mission-mail) for the recipient controls.

## Interactive covert operations

The v7 decoder reads 846 cells in each local day-zero and day-15 world.
The client binds the installed `Covert_Actions_Window`, `lstCovertActionsItem`,
`Covert_Actions_New_Mission` and `Covert_Actions_Mission_Outcome` controls.
Clicking a name selects one cell. Ctrl-click toggles membership in a
selection. A country or status change on a selected row applies to the
selection. Editing an unselected row switches to that cell. A group can
train, disband, change assignment or status, prepare a shared mission
at one destination, cancel or execute. Confirmation uses the existing
GML controls. The training dialog sums the next grade's costs and upkeep
per cell and displays a dash for the group name, grade and duration.
Draft edits and closing an unconfirmed draft send nothing. The creation
dialog accepts a destination and [starting grade](#initial-cell-training).

Free Play sends one order with stable cell IDs in roster order. The
server checks every cell and rolls back the entire group on any invalid
order. Treasury, relations, reports and the random stream share that
boundary. An accepted order can contain unsuccessful mission outcomes.
Reports open individually in roster order. One execution is limited to
the 100 reports retained by the session. The atomic group and common
destination constraint are local decisions. Shift-range selection
remains open.

The server charges once per cell on preparation. Cancelling a preparing or ready
mission returns the cell to Active without a refund. The refund rule
needs reference captures. Creation takes 1–8 months according to grade.
Activation takes 28 days, training 120, deployment 40 and
preparation 60. A dormant cell activates before training or preparation.
The timer carries elapsed time across that boundary. The first settlement
uses the world's starting cursor. Upkeep updates only the affected owners.

The interactive path supports Espionage and Sabotage in 27 civilian sectors
and four research branches, plus the two abstract political stability
missions. Military sabotage requires at least medium complexity. Government
replacement stays disabled. The server verifies the assigned country,
potential attribution pairs and required effect data before charging and
again at execution. Missing bilateral records cannot be synthesized.
The active home roster and population band determine defense. A failed
mission can cost the cell. A successful mission can leave research unchanged
when no eligible level is higher. The outcome distinguishes this case.

Civilian effects change regional volumes, then refresh held production
and market shares. Military effects change eligible branch levels or
fractional progress. The interactive random stream is independent of
the scheduled system's stream because orders can execute on pause.
Checkpoints include both streams, the remaining time, queued transition
and up to 100 outcome records. The original random sequence, full news
and history and exact monetary timing remain unverified.

SDK 1.5.7 references, relative to the local installation

- Client/Source/sp2_covert_actions_window.cpp lines 50–79, 134–179, 273–300, 383–438, 500–597 and 735–760
- Client/Source/sp2_covert_actions_cell_training.cpp lines 114–180
- Client/Source/sp2_covert_actions_new_mission.cpp lines 39–80, 105–169, 175–241 and 256–357
- Client/Source/sp2_covert_actions_new_cell.cpp lines 55–60, 81–84, 115–120 and 171–201
- includes/common_lib/sp2_data_access_layer.h line 235 and sp2_covert_actions_cell.h lines 145–155
- Client/Source/sp2_covert_actions_mission_outcome.cpp lines 36–52
- Server/Source/sp2_military_event_handler.cpp lines 260–279 and 335–432
- Server/Source/sp2_data_access_layer.cpp lines 2332–2344
- Server/Source/sp2_data_control_layer.cpp lines 4509–4543, 6224–6796, 6837–6890 and 7926–8027
- includes/common_lib/sp2_covert_actions_cell.h lines 34–36, 71–72 and 107–114
