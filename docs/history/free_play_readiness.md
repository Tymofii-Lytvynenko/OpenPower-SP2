# Free Play readiness

> Historical record. See the [current overview](../free_play_readiness.md) for release status.

See the [Block 10 checks](../capability_verification_matrix.md#block-10-verification) for the current evidence and [Spec 07](../spec/07_roadmap_and_reusability.md#current-status--active-roadmap) for milestone status.

## Prior assessment, 2026-12-23

**Decision — keep the sandbox in local testing.** A single player can select
a country, inspect the globe, change laws and budgets, place orders, run
the clock and resume a saved game. Significant workflows and economic
validation remain open. Campaigns and scripted goals are outside this review.

The local Free Play baseline is OpenPower `70e74f5c` and OpenPower-SP2
`2b83caf`. The grant checks below extend that baseline.
Use the sibling engine virtual environment, a local licensed installation
and the [native prerequisites](../spec/native_client.md). Keep all captures,
profiles, extracted tables and reports outside both repositories.

Both Repowise sync commits match Git. Local history coverage is incomplete.
The SP2 status command reported no history despite 11 commits in Git and
the engine reported stale coverage. Use Git for the actual change range
and read new files directly. The index alone cannot certify the working tree.

## Initial cell training

The [creation window](../spec/05_military_and_covert.md#initial-cell-training)
uses the installed four training choices. The GML audit matched 25 paths
for creation and 22 for training. At 1440 × 900, native input verified
that an empty name blocked confirmation. Selecting Veteran and naming
the cell issued no commands before confirmation. The server
charged 110 million, assigned experience 2,500 and scheduled 120 days.
The new cell activated and joined a Recruit in one group. After preparing
and cancelling a mission, a single training request assigned Regular
and Elite as their respective next grades.

A separate production replay created all four grades at a combined cost
of 512 million, alternating between the player's country and country 2.
The game saved on day 29 and reloaded on pause. After resuming, time,
globals and 30 tables matched before advancement and at the 11 remaining
samples around days 30, 60, 120 and 240. The replay used six 100 ms steps
against one 600 ms advance, through day 241. An immediate comparison caught
a JSON list versus tuple mismatch in the last scheduler batch. The
[restore path](../spec/06_ai_and_events.md#restoring-scheduled-turns) now
reconstructs those pairs before publishing the loaded world. Old setup
timers have synthetic mixed-roster coverage.

Run `python -m pytest -qs tests/production_cells.py` in the module
environment. For the native check, use the engine root and a single
graphical session.

```powershell
$env:PYTHONPATH = $PWD.Path
$env:OPENPOWER_NATIVE_CELLS_ONLY = '1'
$env:OPENPOWER_NATIVE_CELL_GROUP = '1'
$env:OPENPOWER_NATIVE_SIZE = '1440x900'
.venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
Remove-Item Env:OPENPOWER_NATIVE_CELLS_ONLY, Env:OPENPOWER_NATIVE_CELL_GROUP, Env:OPENPOWER_NATIVE_SIZE
```

## Mission mail and news

The player controlled Pakistan in a new managed game. The fixture
prepared one player mission on day 56 and advanced the real world to
day 120. India independently initiated a mission against Pakistan.
The result was a failure without capture. The original GML audit
matched all 12 paths of the recipient window.

After loading the paused checkpoint at 1440 × 900, native clicks opened
the incoming result and closed it with btnExit. View on the ready
letter selected cell 12094 with Execute mission available. Filtering
political news hid and restored the public event. Go to event focused
the recorded capital at 73.13° E, 33.67° N. The player, selection,
command count and cell records survived navigation. The shorter dialog
and other attribution cases have synthetic coverage only.

Run the module audit with the sibling engine environment. Run the
graphical test from the engine root with no other graphical session.

```powershell
$env:PYTHONPATH = $PWD.Path
$env:OPENPOWER_NATIVE_CELL_MAIL = '1'
$env:OPENPOWER_NATIVE_SIZE = '1440x900'
.venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
Remove-Item Env:OPENPOWER_NATIVE_CELL_MAIL, Env:OPENPOWER_NATIVE_SIZE
```

## Foreign research missions

The [opt-in policy](../spec/06_ai_and_events.md#foreign-research-missions)
ran on the unmodified local day-zero world with country 184 under
manual control. All 846 starting cells were active at home. Countries
81 and 131 issued orders independently. Both cells were in transit by
day 12 and preparing by day 61. On day 116 one mission was ready
and the other was still preparing. A paused reload and ten more daily
comparisons matched time, globals and all 34 tables using one 600 ms
advance versus six 100 ms advances. Cell 11884 returned to active
status and 12094 was captured. The original player roster and private
reports remained untouched. This tests our deterministic continuation.
Independent original-session decisions and timing remain unverified.

In a separate 1,826-day headless run with country 1 under manual
control, all 193 other countries used the optional administrations.
All 24 reload checks matched time, every table and the controller
and event fields checked by `managed_world.py`. Each sample preserved
the player's starting cells and private report history. By day 1,826
there were 829 cells and 28 countries with cells abroad. The simulation
recorded 165 elections and 172 war declarations. Estimated table storage
ranged from 15,098,559 to 17,131,023 bytes across samples. This excludes
process memory. The test took 1,254.01 seconds including verification
and disk I/O. It does not measure graphical responsiveness or establish
credible decision frequencies.

Run sequentially from the module with the engine environment and
temporary profiles.

```powershell
python -m pytest -q tests/test_foreign_cells.py tests/test_sp2_covert_operations.py
python -m pytest -qs tests/production_foreign_cells.py
$env:OPENPOWER_MANAGED_DAYS = '1826'
python -m pytest -qs tests/managed_world.py::test_managed_free_play
Remove-Item Env:OPENPOWER_MANAGED_DAYS
```

## Distant fleet support

In a new world, play New Zealand (124). The fixture stages a Japanese
declaration and withdraws the player's initial consent to peace. The
player cannot submit the foreign declaration. Country 9 joins the
defense. Fleet 1544 receives a naval attack and fleet 1545 heads toward
water vertex 6034 via 4969. No land group is sent across water on day 8.
Fleet 1545 arrives on day 20. On day 24 the next review issues 14
crossing orders. By day 35 nine regions have changed military control
and region 1587 has an active battle.

The replay compares 0.6-second advances with six 0.1-second advances
on a restored branch. All tables matched at five checkpoints through
day 35, with 31 tables at the first comparison and 34 at the last.
The native check restores on pause at day 8, resumes, observes the ship
at its assigned vertex and checks group 668 at the landing. It leaves
New Zealand under player control. The captures are DISTANT_SUPPORT and
DISTANT_LANDING.

Run the following from the module directory using the engine environment.

```powershell
python -m pytest -q tests/test_passage_planner.py
python -m pytest -qs tests/production_land_objectives.py -k distant_support
```

Run the native check from the engine directory in a dedicated shell.

```powershell
$env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = "1"
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = "1"
$env:OPENPOWER_NATIVE_PASSAGE = "distant"
$env:OPENPOWER_NATIVE_SIZE = "1280x720"
.venv\Scripts\python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

## Managed crossings

The installed scenario starts with a human Irish player. Only the British
declaration is staged on the server. The client cannot act as that foreign
principal. During the first scheduled British turn, the original group
1343 moves over land from Northern Ireland. Groups 1330, 1334 and 1341
also receive supported crossing orders. Fleet 1614 stays in position
and 1615 receives an offshore order. Before this change the planner
excluded all three crossing groups and reassigned both ships.

The interrupted replay matched all 30 tables on day 15 and 33 tables
on days 20 and 23. By day 23, two regions had changed military control
and the two defended destinations had combat records. A separate native
1280×720 run observed both battles and retained the Irish player. The
client test loads a temporary checkpoint and only drives the clock and
camera. No player military order is submitted.

In a second run, the server sends fleets 1614 and 1615 to water vertices
3366 and 3044 on day 8. Both leave support range one day after the
day-15 review. Previously the planner ordered the same three crossings
and all three were cancelled. Group 1334 even left its original region
before losing support. With the forecast, all three groups stay parked.
Group 1343 still enters region 1032 over land and starts the only battle.
The branches matched all 30 tables on days 8 and 15 and all 33 tables
on day 21. The human principal could not issue either fleet order.

An isolated review with two days left on both fleet orders measures
submissions to the server. Checking only individual routes took 70
attempts for one accepted overland order. Screening parked groups by
their minimum readiness and travel time reduced this to one attempt
with the same outcome. This count measures work in the planner.
Run `tests/production_land_objectives.py` with
`-k "parked_groups or departing_fleets"` to repeat both cases.

The synthetic tests compare the forecast with live execution in 48
combinations of group readiness, fleet readiness, route length and
elapsed time. They also cover two landings on one route, replacement
support and a manual crossing saved by cancelling the fleet departure.

From the module directory, run the graph, command and replay checks.

```powershell
python -m pytest -qs tests/test_managed_crossings.py tests/test_land_objectives.py
python -m pytest -qs tests/production_land_objectives.py
```

From the engine directory, use a dedicated shell for the native run.

```powershell
$env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = "1"
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = "1"
$env:OPENPOWER_NATIVE_PASSAGE = "managed"
$env:OPENPOWER_NATIVE_SIZE = "1280x720"
.venv\Scripts\python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

The independent weighted-path check uses 160 generated graphs, reversing
edge order and comparing minimum cost with repeated relaxation. The
64 direction combinations also cross-check planning against actual
server acceptance. Five isolated runs of the same five British orders
with four Polars threads took a median 825 ms before grouping edges and
406 ms after. All five vertex sequences matched. The timing covers one
scheduled planning pass with a staged conflict. End-to-end session
latency and overall world throughput require separate measurements.

## Wartime crossings

For a supported landing in the installed world, start a new game as the
United Kingdom. The isolated native smoke selects group 1323 in England,
chooses Move in region 1032 and checks that the war table has not changed
while the original confirmation is open. Yes dispatches the military
order. After four days of preparation and the route through Wales and
water vertex 3339, the server starts a battle with Ireland. The arrival
capture shows the Battle marker. Run from the engine directory.

```powershell
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = "1"
$env:OPENPOWER_NATIVE_PASSAGE = "war"
$env:OPENPOWER_NATIVE_SIZE = "1280x720"
.venv\Scripts\python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

From the module directory, repeat the server checks with a temporary
profile and the installed graph.

```powershell
python -m pytest -qs tests/test_wartime_passage.py tests/test_sea_passage.py
python -m pytest -qs tests/production_movement.py -k crossing
```

An unsupported initial order to region 71 rolled back the declaration
and preserved every table. The successful Irish order saved mid-crossing
with 240 pending minutes. All 32 tables matched at the first combat
snapshot after restore with local discovery disabled.

A separate declaration against country 9 tested passage to Northern
Ireland with hostile fleets present. The two eligible supporting fleets
had capital record values of 215,400,000 and 2,110,399,968. Of the 22
deployed non-naval groups in England, 19 qualified. The three denials
(1338, 1344 and 1345) preserved all tables. Synthetic tests also exercise
36 combinations of distance, opposition, value and ship type. See
[wartime crossings](../spec/05_military_and_covert.md#wartime-crossings)
for SDK discrepancies and the remaining approximations.

## Peaceful crossings

New worlds retain all 164,094 directed links between land and water in
the installed loose graph. Older checkpoints retain their saved topology.
The [movement contract](../spec/05_military_and_covert.md#peaceful-crossings)
explains the land preference, provisional timing and last land position.

```powershell
python -m pytest -qs tests/test_sea_passage.py tests/production_movement.py
```

An independent reverse traversal checked 1,095 groups away from a
controlled capital. The server found routes for 1,092 across 114
countries, including 55 crossings. Three groups lacked access. Another
341 were already there and one had no controlled capital. The synthetic
sweep checks 64 combinations of forward and reverse shore and water
links, plus interrupted movement and split versus batched advancement.

The British group 1323 took four days to prepare and travelled from
England through Wales to Northern Ireland. The checkpoint in Wales
retained one day of travel and 240 pending minutes. With discovery
disabled, five separate server steps matched a single restored batch
across all 29 tables. The restored session could plan the return through
Scotland.

From the engine directory, the isolated native smoke uses an ordinary
new British game at 1280×720. It selects group 1323, opens the context
menu on Northern Ireland, submits Move and checks the accepted route,
the arrival snapshot and the player identity. The restored return order
above is a separate headless check.

```powershell
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = "1"
$env:OPENPOWER_NATIVE_PASSAGE = "1"
$env:OPENPOWER_NATIVE_SIZE = "1280x720"
.venv\Scripts\python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

## Return after passage ends

Before this fix, OpenPower-SP2 rejected group 1294's return from 1854 to 2354
after country 181 left agreement 115. Replaying the same visit now
allows the group to leave while denying a new visit. A save with 720
pending minutes retained the route. The next nine fixed steps and a
single 0.9-second advance after restore produced identical clocks and
all 28 tables. The separate treaty-ordered withdrawal still matched
all 29 tables after restore.

In OpenPower-SP2, run the following with the engine environment active.

```powershell
python -m pytest -qs tests/test_land_exit.py tests/test_military_withdrawal.py tests/test_region_trade.py
python -m pytest -qs tests/production_withdrawal.py tests/production_access.py
```

The synthetic sweep enumerates all 27 assignments of three controllers
to three intermediate regions. A second pair of routes differs only
in acceptance of a regional exchange. A pending proposal leaves the
route usable. Settlement changes the destination's controller and the
visitor stops in region 5 before entering region 2.

For the native check, use a fresh PowerShell session in OpenPower.
The harness stages a lawful visit in a temporary profile. The player
leaves the agreement in Treaty Details and uses the existing globe
context menu to return home. The test positions the camera and checks
the group selection, both receipts, route and final arrival.

```powershell
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = '1'
$env:OPENPOWER_NATIVE_WITHDRAWAL = 'guest'
$env:OPENPOWER_NATIVE_SIZE = '1280x720'
& .venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

## Scrolling the unit list

Run `python tests/run_native_audit.py --cases roster` from the module root
to check design inspection during scrolling. The audit selects a newly
visible interior row per available class on each page. A double-click
must select the unit and open its named design for equipment only.
SDK 1.5.7 `sp2_unit_list_window_new.cpp` lines 142–156 exclude personnel.
The test observes both widget activations. Separate single-click bridge
commands crossed the 400 ms threshold on a slow frame. The probe now
queues the complete gesture through isolated native input.

At 1440 × 900 the native audit reached 363 US units over 32 pages.
It checked 34 gestures, opened and closed 26 equipment designs, and
kept the design window closed for eight personnel rows. The longest
observed interval was 312 ms rounded. There were no command submissions.

The production adapter check in `tests/production_roster_rows.py` feeds
the sorted row indices to the panel selection handler and compares each
selection against an independent join on the unit's design ID. It
checks all 9,362 units across 194 countries, including 3,851 personnel
rows that must leave the previous design unchanged. It renders the
selected design once per country and design pair (4,125 pairs). The
check uses read-only country views and must issue no orders.

In the configured engine directory, set `OPENPOWER_NATIVE_ROSTER_ONLY=1`
and `OPENPOWER_NATIVE_SIZE=1280x720`. Run
`.venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py`.
Repeat with `OPENPOWER_TEST_PIXEL_RATIO` set to `1`, `1.25` and `1.5`.
The isolated client selects the USA, opens the country roster with L
and scrolls with the mouse wheel. It compares row IDs against the server
snapshot, checks text widths and the native clip boundary, selects the
last unit and verifies that inspection issued no orders.

The original native list hid the sale marker under the scrollbar. All
three runs reached 363 distinct units, including 36 listings, and
selected #8488 at the bottom. Each checked 415 distinct combinations
of field and value against the text sent to the renderer.

A separate local measurement reused the formatted cells from
`tests/production_roster_rows.py` for all 9,362 day-zero records.
Group equal strings per column, count occurrences and compare the
engine's `_fitted_text` output with and without the row's fallback
sizes in a native frame. The eight regular fields per unit and 540
sale markers give 75,436 cells per scale.

| Display scale | Truncated at the original sizes | Truncated with fitted text |
| --- | ---: | ---: |
| 100% | 652 | 0 |
| Emulated 125% | 620 | 0 |
| Emulated 150% | 620 | 0 |

At 100% the original losses comprised 540 statuses, 60 names, 12 types,
13 upkeep amounts and 27 prices. This checks the installed labels and
font. Physical HiDPI, other localizations and custom designs remain
unverified.

## Free Play country grants

[Block 14 setup and restore](../capability_verification_matrix.md#141-native-free-play-setup)
covers the normal UI launch path. Search for a country, select it,
set **AI for other countries** and choose **Start Free Play**.
The paused hourglass menu can stop or restart administrations.
The aggressiveness slider and player advisers have independent effects.

From OpenPower-SP2 with the engine environment active, run
`python -m pytest -q tests/test_country_management.py`. Fifteen cases
add an extra grant in a manual, managed or suspended session. Both
restoring the altered slot and changing management must fail. The
original slot still loads and rejected changes leave the session intact.

With the local installation available, run
`python -m pytest -qs tests/production_ai_options.py tests/managed_world.py`.
The selection sweep imports the day-zero world once and starts a fresh
server session from a copy for every active country. Across 194 choices,
each player kept exclusive control. The other 193 countries gained
controllers at launch, lost their grants on suspension and regained
them on restart. This covers startup and management transitions for
all choices. The longer replay tests use a single player country.

## Foreign battle decisions

Run `python -m pytest -qs tests/production_naval.py -k "efficiencies or unhittable"`.
All 400 installed matchup rows were checked against a scalar read.
130 have zero efficiency for both weapons. All 23,400 cross-country
ordered pairs of the 154 deployed fleets have at least one potentially
effective type. The test separately excludes 194 permanent reserves.
Including single types that can remain after losses or a split gives
44 ineffective matchups among 46,656 ordered land compositions and
60 among 3,364 naval compositions. These are eligibility comparisons,
not battle outcomes or estimates of withdrawal frequency.

The paired scenario splits four units of type 9 from Albania's fleet
1463. The test stages a bilateral war and a contact with fleet 1491
of country 32, whose type 17 cannot hit type 9. With foreign management
enabled the controller chose the installed Retreat strategy on day 3,
exited on day 6 without casualties and left the war active. With management
off the same engagement continued. Neither run changed the player's
strategy. All 31 tables matched across each of three checkpoint comparisons
in each branch. The two policies intentionally have different outcomes.
The [controller rule](../spec/06_ai_and_events.md#foreign-battle-withdrawal)
does not claim equivalence to original-game AI.

## Coalition fleet withdrawal

Run `python -m pytest -qs tests/test_fleet_contact.py tests/production_naval.py -k "coalition or contact_repair"`.
In the installed world Albania declared war on Italy. Foreign controllers
formed two contacts. On day 51 fleet 1609 joined fleets 1463 and 1491.
The player could not issue the foreign retreat. The test submitted it
through country 177's own controller grant. On day 52 that fleet was ready,
the other two kept fighting, and the separate 1464/1477 encounter stayed
active. Country 177 remained in the historical participants. Previously
the retreat left fleet 1609 marked busy until the whole battle ended.

All 32 tables matched across withdrawal. A second checkpoint deliberately
restored the obsolete fleet ID twice. Loading it recovered the live roster
before the first command. All 32 tables matched the clean branch each day
through day 55 using six short steps against a single daily advance.
Synthetic checks also cover peace, loss of a fleet, re-entry and 100
generated combinations of missing, withdrawn, duplicate and active groups.
The coalition retreat was staged. The separate [decision test](#foreign-battle-decisions)
exercises a controller-selected withdrawal in a bilateral encounter.

## Counterattack with and without allies

Run `python -m pytest -qs tests/production_field_defense.py`. The attack
on region 878 now has two explicit contexts. In an existing bilateral
conflict, Greek fleets 1529 and 1530 met Albanian fleets 1464 and 1463
on days 22 and 26. Both naval battles continued after the ground retreat.
In a new declaration, countries 32 and 17 sent fleets 1491 and 1477
instead. There was no sea battle on day 30, one on day 31, still one
on day 45 and two on day 46. The last checkpoint comparison matched
all 33 tables. In both cases Albania took region 878, Greece recovered it,
and the player kept control of Albania. These timings describe the local
world and the current controller schedule.

## Peace during movement

Run `python -m pytest -qs tests/test_land_attack.py tests/test_fleet_contact.py tests/production_land_objectives.py`.
Previously, settling and reopening a war on pause let an old order cross
two regions and start a battle. The server now revokes that order at
settlement. Tests cover mobilization, mid-route interception, overlapping
wars, unrelated travel and rollback after a publication error.

The installed world supplied 621 directed borders for 154 attacking
countries in isolated conflicts. The controller proposed 2,132 targets.
In each of the 466 cases with an advance, the first routed group stopped
when the test settled the war. The other 155 produced no advance.
In the Greece–Albania case, checkpoint branches matched all 30 tables
after six days and all 31 tables across eight further days after peace.
The test supplied the declaration and peace command. Foreign planning
selected the advance. This does not measure how often an autonomous
country should seek peace.

## Party status and ratings

Run `python -m pytest -qs tests/test_party_policy.py tests/production_party_policy.py`.
The day-zero sweep exercised 1,251 records in multiparty democracies.
It prohibited and legalized 1,078 opposition parties, protected 155
incumbents, rejected 14 requests requiring single-party government
and retained four rows with an inconsistent ruling roster. No substitute
leader was inferred. A second test saved Albania with party 3 prohibited,
advanced five days in two different step partitions and legalized it.
All 28 tables, the clock and both political reports matched.

For the native check run `tests/native_client_smoke.py` from the engine
with `OPENPOWER_NATIVE_MOVEMENT_ONLY=1` and
`OPENPOWER_NATIVE_EVENTS_ONLY=party`. Internal_Laws changed the first
opposition row in Albania twice. Country ratings stayed unchanged before
each Apply. Both reports, status and ratings survived F3 and reload.
The political filter and Go to event worked at 1280 × 720 with 100%
and emulated 125% and 150%. See the [party status contract](../spec/04_politics_and_diplomacy.md#political-party-status).

## Border policy and reactions

Run `python -m pytest -qs tests/test_border_policy.py tests/production_border_policy.py`.
The installed test runs both direct and batched changes from each active
country and checks all 37,442 directed comparisons across 18,721 stored
pairs. Each comparison checks the clamped changes in SDK order. Every
pair outside the actor's relationships must stay unchanged. Repeating
the same order after restoring a save must preserve all tables and reports.

In the day-zero fixture, 193 countries can change both flags together.
Country 194 is in anarchy, has leader ID zero and its only party, 2143,
is out of power. The emigration decision would require a government
transition. Both entry points reject it without partial effects.
Immigration remains independently writable for that country.

Run the [native border scenario](../spec/native_client.md#country-inspection-and-borders)
at 1280 × 720 with `OPENPOWER_NATIVE_BORDERS_ONLY=1` and movement-only
mode unset. The four Apply receipts, all bilateral rows, stability and
political reports passed at 100% and emulated 125% and 150%. The SDK
rules and the unresolved government dependency are described in
[border policy](../spec/04_politics_and_diplomacy.md#border-policy).

## Regional ownership in Event_Log

The [regional exchange scenario](#regional-trade-and-continuation)
also checks the two political handovers in Event_Log after F3 and
reload. For regions 2 and 50 the political filter hides and restores
both rows. Go to event focuses the corresponding map point without
changing selection, the player principal or the command count. Tested
at 1280 × 720 with 100% and emulated 125% and 150% scaling.

Run `python -m pytest -q tests/test_region_trade.py tests/test_annexation.py tests/production_trade_mail.py tests/production_annexation.py`
from SP2. These checks cover acceptance, refusal, rollback, unchanged
third-party occupation, the owner pair on each swap, and the first
settlement after the 180-day annexation deadline. The
[event log contract](../spec/native_client.md#public-event-log) separates
the public change of control from private trade terms.

## Constitutional news

Run `tests/native_client_smoke.py` from the engine with
`OPENPOWER_NATIVE_MOVEMENT_ONLY=1` and `OPENPOWER_NATIVE_EVENTS_ONLY=constitution`.
Albania selects Durres in the Constitutional_Form dropdown, declares
martial law in the same Apply, then lifts it in a second order. Save
with F3, return to setup and load the checkpoint. Mail_Window has two
private receipts. Event_Log shows exactly three public changes. The
political filter hides and restores all three. The declaration still
centers the camera on Tirana. The move and repeal center it on Durres.
No navigation step changes the selection, player or command count.

`tests/test_constitution_news.py` checks stale and rejected commands,
rollback, historical positions, the 50-item limit and recovery after
the last region falls. In `tests/production_trade_mail.py`, 41 paired
exchanges between single-region countries produced 82 final capital
reports. The intermediate loss of both capitals stays inside the trade.
The [native contract](../spec/native_client.md) documents the SDK calls.
These bindings do not enable government changes or election overrides.

## Interrupted production

The queue, delivery estimate and managed procurement now use the same
observed GDP and infrastructure. Previously a zero input could be
replaced with a positive default. A producer with GDP of one billion
and zero infrastructure now has zero points. At ten billion and zero
infrastructure it retains half a point under the same SDK formula.

`tests/test_production_timing.py` covers six capacity combinations and
seven interruptions after half a unit of work. The retained fraction
and payments survived an in-memory restore. On the installed day-zero
world, `tests/production_procurement.py` also covers an Israeli order
from the United States using an isolated on-disk slot. The test sets
the producer's inputs directly and advances only its production system.
The queue made no progress beyond setup over 17 updates. Restoring
capacity delivered one unit on the next update, with no repeat delivery
and all 29 tables equal across both branches. In separate full-session
orders the initial estimates of 16 and 26 days matched delivery, with
30 and 31 tables respectively matching after restore. Verify a capacity
loss driven by the economy during a live session separately.

## Reinforcements after a change of orders or capital

A parked group preparing to depart used to absorb reinforcements sent
to its position. A controlled reproduction sent 400 new units along
the earlier route of 32 units. The 400 now stay at the destination.
Cancelling the departure before the arrival allows the stationary
group to receive them. This covers capital, map and foreign orders.

In `tests/test_land_reinforcement.py`, a scheduled foreign country loses
its capital, deploys at the remaining regional capital, loses the last
region, and gets its stock back. After control returns, its next review
deploys the stock again. The uninterrupted and restored military systems
agree on the final tables, globals and system state. This is a synthetic
four-day scenario with explicit changes of control and an in-memory
checkpoint.

The installed day-zero graph has 2,605 land regions. Of 1,188 with more
than one vertex, 519 in 122 countries are under home control and have
no city. The old single-row lookup rejected all 519 as potential regional
capitals. `tests/production_reserve_drop.py::test_all_regional_capital_locations`
checks every region in both row orders against its lowest indexed vertex.
This checks location resolution, not the probability of losing a capital.
The [deployment contract](../spec/05_military_and_covert.md#managed-reserve-deployment)
records the remaining SDK approximations.

## Movement denials

Run `tests/native_client_smoke.py` from the engine with
`OPENPOWER_NATIVE_MOVEMENT_ONLY=1` and `OPENPOWER_NATIVE_ATTACK_ONLY=denial`.
Add `OPENPOWER_NATIVE_MULTI_MOVE=1` for the paired case. On the installed
day-zero world, Albania selected group 7 (groups 6 and 7 at emulated 125%),
cancelled entry to region 374, then confirmed. Each selected group received
one server rejection for an inaccessible overland route. The window showed
both reasons in a scrollable list in the paired run. The client snapshot
showed no change to groups or wars. Closing the list sent no command and
the next five frames stayed clear. Tested at 1280×720 with the native
100% and emulated 125% and 150% layouts. The outer frame has three extra
logical pixels below the original slots to prevent a second scrollbar.

`tests/test_movement_denial.py` covers staggered and mixed outcomes, stale
history, duplicates and a changed player. These are synthetic checks.
Native refusal coverage is limited to land orders. The exact SDK behavior
for grouping replies has not been established.

## Options and automatic checkpoint recovery

Run `python tests/audit_ui_layouts.py` and `python -m pytest -q tests/test_free_play_options.py`
in the module environment. All 61 paths of `Options_Window` matched the installed
catalog. For the isolated native smoke set `OPENPOWER_NATIVE_MOVEMENT_ONLY=1`,
`OPENPOWER_NATIVE_OPTIONS=1` and `OPENPOWER_NATIVE_SIZE=1280x720`. From the
engine run `.venv\Scripts\python.exe ../OpenPower-SP2/tests/native_client_smoke.py`
with the module environment. Repeat separately with `OPENPOWER_TEST_PIXEL_RATIO`
set to 1.25 and 1.5. The 150% run also set `OPENPOWER_SP2_FOREIGN_MANAGEMENT=1`.

All three runs rejected quick, discarded a draft, visited all three tabs,
persisted the player name and changed AI aggressiveness from 0.5 to 0.75.
The command receipt and snapshot were checked separately. The roster
remained empty at 100% and 125% and retained all 193 foreign administrations
at 150%. No country grant changed. The subsequent incremental autosave
produced its own executed receipt.
The test advances a controlled client timer while paused. After changing
speed, the load picker replaced the server and restored Autosave0000 at
05:29, speed 1, paused, with the same country and counter 1. Physical HiDPI,
audio and legacy renderer detail remain open. The display name is local
and has no effect on command authority.

Run `python -m pytest -q -s tests/production_ai_options.py` with the installed
world. A second new game inherited 0.75 with management disabled and set
its preference to 0.25. The earlier save retained 0.75, 193 foreign grants
and 240 pending minutes. Six individual 100 ms steps and a single 600 ms
advance produced identical clocks, controller state, review deadlines and
all tables at days 1 (28 tables), 30, 60, 90 and 91 (29 tables). This
checks continuation under different step partitions. AI balance remains deferred.

## Strategic reserve delivery

Start a fresh US session from the installed day-zero world. Order one
unit of design 1116 at normal settings. The installed replay delivered
it on day 55. It remained in the permanent reserve until deployment.
The map command increased the world inventory from 4,416 to 4,417,
kept all original rows and created no conventional group. Repeating the
command failed. After a checkpoint, single 600 ms and six 100 ms advances
at speed five matched on time and all 30 tables on each of three days.

From SP2 run `python -m pytest -q tests/test_strategic_reserve.py` and
`python -m pytest -q -s tests/production_strategic_inventory.py tests/production_design_editor.py tests/production_delivery.py`.
The latter also verifies stock carrier links, 3,686 country and design
permissions, production and cancellation for 19 designs and commercial
deliveries. No original executable was used to confirm upkeep prices.

In the installed replay the player also disbands delivery 9599 and
saves after its removal. The next production cycle issues 9600 on both
branches. The old disband command is rejected, the replacement remains
present and every table matches. The numeric IDs describe this starting
world. The test requires monotonic allocation across the checkpoint.

For the native path, use the configured engine with a fresh shell.

```powershell
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = "1"
$env:OPENPOWER_NATIVE_DEPLOY = "strategic"
$env:OPENPOWER_NATIVE_SIZE = "1280x720"
$env:OPENPOWER_TEST_PIXEL_RATIO = "1.5"
& .venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

The native run passed at 1280 × 720 at 100% and emulated 125% and 150%.
It selects country 184, orders from the Strategic category,
advances the clock until the production queue clears, pauses and uses
Deploy to Capital on the delivered row. Strategic_Warfare displays
1,072 items after starting with 1,071. F3, F10 and Load Checkpoint
restore on pause with matching inventory, units, groups, countries and
production queue. The [deployment contract](../spec/05_military_and_covert.md#strategic-reserve-deployment)
describes the cost estimate and unavailable data.

## Player reserve deployment

The cityless capital fixture covers conventional and strategic reserves
for a controlled regional capital, an absent location and a foreign
region. Only the controlled capital accepts either order. The day-zero
world has one bare regional capital flag and no positive regional
capital example. See `tests/test_strategic_reserve.py`.

Run `python -m pytest -q -s tests/production_reserve_drop.py` with the
module test paths below. The day-zero check covers 41 naval reserve stacks
from 28 owners. It checks an eligible and an ineligible site for each.
The installed graph links 1,060 regions in 152 countries to 814 distinct
water nodes. The Australian reserve reached the map on day two. A US
ship took 21 days to build and five more days to reach its chosen site.
Saving after a partial day of travel and restoring with different step
batches preserved all 28 and 30 tables respectively at each daily check.
Both fleets accepted a subsequent movement order.

For the native drag, set `OPENPOWER_NATIVE_MOVEMENT_ONLY=1`,
`OPENPOWER_NATIVE_DEPLOY=1` and `OPENPOWER_NATIVE_SIZE=1280x720` for
the native smoke below. The Australian row produced one receipt and a
deploying group at the picked coastal site. Exact player placement rules
and automatic ballistic submarine loadouts remain open.

## Managed naval reserves and procurement

Use the same local installation and isolated test paths. No player
adviser is required. Run the controlled cases together with

```powershell
& $python -m pytest -qs tests/test_naval_reserves.py tests/test_naval_procurement.py tests/production_naval_reserves.py tests/production_market_stock.py tests/production_war_procurement.py
```

* The starting market contains all 41 naval reserve stacks. In a scenario
  with Australia as the player, seller commands withdrew all 41 listings.
  The foreign controllers deployed 40 stacks from 27 countries into 35
  fleets by day 18. The player retained unit 9100. The day 11 checkpoint
  captured reinforcement in transit. All 29 tables, time and globals
  matched during the remaining daily checks.
* In a controlled start with existing bilateral wars against the US,
  countries 64 and 70 acquired five used ships and
  ordered three from a domestic producer. After saving, both runs made
  peace on day nine. All eight ships were deployed by day 40. All 32
  tables, time and globals matched after each day of resumed play.
  With new declarations, country 70 also defended the US against 64.
  Country 64 made no purchase. Country 70 built five ships. Three formed
  new ready groups and two reinforced parked fleet 1529. Both branches
  agreed on the deployment and all 32 tables by day 40.
* Across 193 isolated opening conflicts, 178 decisions matched the control
  without coastal metadata. Seven buyers chose listed vessels and five
  ordered domestic vessels. Three countries that previously placed an
  order found no qualifying naval acquisition. The [decision rules](../spec/06_ai_and_events.md#wartime-equipment-orders)
  use estimated branch ranks. These tests establish repeatability and
  command routing. They do not validate the source's hidden ranks.

### Five years with third-country reactions

Player 1 and 193 foreign administrations reached day 1,826 in 869.41 s
in the first run. All 24 checkpoints matched across the next daily
boundary. The final world had 34 tables, 11,731 fiscal reviews, 1,236
accepted changes, 165 elections and 24 wars, one still active. Earlier
results with five wars in 486.62 s predate third-country reactions.
These timings cover different workloads.

The old end-state comparison assumed no new ships or ownership changes.
Seven surviving stacks no longer matched their starting ID and owner.
The final roster contained 4,976 ships against 6,288 at import. The
35 sea battles reported 1,328 losses. The difference between casualties
and net decline requires an independent record of production.
The instrumented rerun collects successful deliveries, used transfers
and actual damage on one continuation. The audit reads the temporary
`naval_flows.json` next to the test profile, outside the save. Keep that
file with the test run when following the reproduction commands.

Both runs matched at 24 samples and in all 34 final tables. The audit
reconciled every owner's inventory by design. Production delivered 16
ships, and 26 used ships changed hands. Transfers cancel in the world
total, giving 6,288 + 16 − 1,328 = 4,976. The restored battle records
agree with damage totals when countries 86 and 184 are grouped for
their shared side in battle 34. These records alone cannot assign
coalition losses to individual owners. Of 41 initial reserve listings,
16 disappeared from the market and ten stacks reached sea with their
original owners.

## Membership review performance

Three checkpoints from the [Greece replay](#five-years-with-greece-under-manual-control)
were restored with four Polars threads and 193 foreign administrations.
The baseline was SP2 `10727982` and engine `b00c35a1`. For each checkpoint
the first replay warmed up the process. The figures are medians of three
subsequent replays in milliseconds. The departure column times the policy
and commit on a separate copy just before the membership review. The day
column times a complete 600 ms speed-five advance on the original branch.
The columns overlap and must not be added.

| Day settled | Exits | Personal notices | Departures before | Departures after | Day before | Day after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 181 | 24 | 21 | 633.0 | 159.0 | 1,380.3 | 706.5 |
| 271 | 35 | 24 | 838.9 | 172.5 | 1,457.0 | 600.7 |
| 361 | 27 | 25 | 730.2 | 178.1 | 1,399.4 | 672.0 |

Each departure updates the roster seen by later decisions. The server
now publishes that table once for the review. The membership score
keeps the order of REAL32 additions. Bilateral targets are evaluated
in columns with the existing government lookup, live law overrides,
culture restrictions, clamps, treaty contributions and hostile overrides.
No government adjustment was added.

The uninterrupted year matched the baseline's tables and globals on
days 180, 181, 270, 271, 360 and 361. The comparison converts the
checkpoint's scheduled country lists back to tuples. Ten response
history samples, including day 365, matched byte for byte. All 73 notices
in that year concerned distinct country and treaty pairs. The per-day
measurements exclude graphics and IPC and do not predict a full-year
speedup. Even after batching, two of the three days exceeded the
600 ms available at maximum speed. The late-game spikes after year four
need separate profiling.

Run `python -m pytest -qs tests/production_relation_targets.py` in the
module test environment. All 18,721 bilateral targets matched the
ordered scalar calculation in each of nine local saves. The column
calculation took 10.9–12.2 ms and the reference took 209.5–222.3 ms
per world. These figures exclude import. Use
`tests/test_relation_batches.py` for cancellation, threshold, rollback,
authorization, reordered IDs and generated policy checks. Local
reproduction scripts and logs are in
`%LOCALAPPDATA%/OpenPower/Verification/RelationBatches-20261223`.

## Simulation cost and continuation

### Movement order writes and sustained responsiveness

The server updates the ordered formation in its existing row position.
The rest of the roster stays in Polars. Route search, eligibility,
waypoints and costs use the same code.

A paired headless replay restored the same day-365 checkpoint for
both versions. The checkpoint included 193 foreign administrations.
With four Polars threads, the harness ran days 366–450 alternately on
each version and compared clock, globals, system state, revisions, and
all 36 tables after every day.

| Time in seconds | Before | After |
| --- | ---: | ---: |
| All 85 days | 46.539 | 45.258 |
| 71 movement orders | 3.309 | 2.243 |
| Day 407, slowest in both runs | 2.735 | 2.290 |

The paired harness is `final-movement-pair.py` under
`%LOCALAPPDATA%/OpenPower/Verification/SustainedLatency-20261223`.
Use the module test environment. Set `OP_LAG_SLOT` to a day-365 managed
checkpoint from `OPENPOWER_MANAGED_DAYS=365` and
`python -m pytest -qs tests/managed_world.py`. Save the output of
`git show 250d9deb:modules/sp2/systems/sp2_movement.py` as a temporary
Python file and set `OP_ORIGINAL_MOVEMENT` to its path.

For IPC timing, run from OpenPower with the engine on `PYTHONPATH`,
`POLARS_MAX_THREADS=4` and a quiet machine. Use
`python ../OpenPower-SP2/tests/free_play_latency.py --seconds 65 --checkpoint $slot`.
The probe copies the slot into a temporary profile, retains its saved
controller grants and polls snapshots at about 60 Hz. To sample a fresh
managed world, omit `--checkpoint` and set
`OPENPOWER_SP2_FOREIGN_MANAGEMENT=1`. The client polls IPC without drawing.

Each IPC sample sent and observed all 378 commands.

| 65-second sample | Send to receipt p95 | Receipt to client p95 | Send to client median / p95 |
| --- | ---: | ---: | ---: |
| Fresh managed world | 272.49 ms | 317.12 ms | 158.79 / 418.68 ms |
| Day-365 restore before the change | 1,079.73 ms | 397.49 ms | 368.65 / 1,288.24 ms |
| Same restore after the change | 974.23 ms | 406.47 ms | 374.48 / 1,103.17 ms |

The baseline restored sample reached the next membership boundary.
The optimized sample settled one more day and ran that review in a
906.46 ms step. These are individual wall-time samples, so the
paired 85-day replay is the comparison at identical game time.

### Land route preparation

Land routing validates all vertex IDs, then filters the graph by
eligible controllers before reading coordinates. The completed path
looks up only its own vertices. For each movement order, the waypoint
check reads the required controllers together and reuses the default
access costs. A supplied checker still runs for every waypoint in
route order.

The same day-365 managed checkpoint was restored on both sides of an
85-day replay, with four Polars threads and alternating branch order.
The comparison to SP2 `80b08d85` matched all 36 tables, table revisions,
time, globals and runtime state on every day.

| Time in seconds | Before | After |
| --- | ---: | ---: |
| All 85 days | 45.351 | 45.034 |
| 71 movement orders | 2.233 | 1.914 |
| 51 land-route plans | 0.833 | 0.656 |
| Day 407, slowest in both runs | 2.289 | 2.089 |

The paired replay checks route parity. Focused tests cover invalid
graph IDs, directed crossings and waypoint checks. Run
`tests/production_movement.py` with
`-k 'capital_routes_agree or crossing_continues'` for the installed graph
and staged checkpoints. The [native crossing](#peaceful-crossings)
uses the in-game Move menu.

For the pair, run `final-route-pair.py` under
`%LOCALAPPDATA%/OpenPower/Verification/RouteCosts-20261223` with the
module test environment. Set `OP_LAG_SLOT` to the managed day-365 slot.
Set `OP_ORIGINAL_MOVEMENT` and `OP_ORIGINAL_LAND` to temporary Python
files from `git show 80b08d85:modules/sp2/systems/sp2_movement.py` and
`git show 80b08d85:modules/sp2/systems/land_routes.py`.

### Economic event preparation

Two versions advanced the same installed world alternately for 36 days
per setting. Both compared all 30 tables, time, globals and system state
each day. The current implementation restored both day-36 saves and
advanced them for seven more days, using one 600 ms step or six 100 ms
steps per day. Both management settings matched.
With four Polars threads, caching the rounded daily rates reduced total
event preview and selection from 347 to 280 ms without foreign management
and from 369 to 295 ms with management. Total time for the 36-day replay
moved from 6.073 to 6.033 s and from 8.176 to 8.094 s, respectively.

The 22-second IPC probe received all 129 receipts in both runs. Its
p95 command-to-client latency moved from 295.41 to 293.31 ms, with a
median daily step of 156.00 and 155.03 ms. These single samples exclude
rendering and do not establish a change in perceptible input delay.

### Earlier production batching

The production replay starts the USA from the local day-zero save with
193 foreign administrations, four Polars threads and speed five. Each
sample advances one complete day in one 0.6 s call. Startup, importing,
rendering and profiling are outside the timing window.

| 30 simulated days | Total time | Median day | Slowest day |
| --- | ---: | ---: | ---: |
| Before numeric batching | 9.114 s | 277 ms | 572 ms |
| After numeric batching, before the row audit | 6.949 s | 211 ms | 449 ms |
| After column projection, two direct runs | 6.473–6.674 s | 196–203 ms | 432–446 ms |
| Reproducible pytest replay | 6.522 s | 200 ms | 433 ms |
| Regional demand and production batching | 5.824 s | 174 ms | 430 ms |

The direct runs including regional batching matched the pre-optimization run through day 37 on
all 26 table schemas, row order, values and serialized globals. The
pytest replay also restored a day-30 checkpoint and compared all tables
and selected control state every day through day 37 using six 100 ms
steps against one 600 ms call. These comparisons cover the same SP2
implementation before and after batching. They cannot establish parity
with the original executable or measure the player's input latency.

The AST scan covered 104 module files. The number of `to_dicts()` sites
fell from 74 to 71 and named `iter_rows` sites from 65 to 61. In the
first 12 days, direct module calls exposing named rows to Python covered
1,120,444 input cells before projection and 127,283 after. The probe
counts the requested shape, including any unconsumed iterator tail.
It excludes tuple iteration, NumPy access and internal Polars calls.
The measured time reduction includes earlier partnership and research
batching. Allocating fewer dictionaries accounts for only part of it.

In the five-year endurance fixture the original run took 407.78 s,
the first batching pass took 282.95 s and the regional pass took 241.34 s.
The runs ended after 21,911 turns with the same aggregate cash. Country
economics took 96.09 s in the regional pass. The three 730-day pilot trials
took 265.58 s compared with 463.54 s earlier. These samples preceded the
interactive cell mission changes. A separate comparison of 59,400 regional
demand values matched bit for bit, including nullable and rechunked inputs.

`tests/test_simulation_equivalence.py` checks exact arithmetic against
scalar formulas, including duplicate members, overlapping treaties,
empty allocations, zero budgets and rank ties. The ranking pass preserves
the previous truth test for imported nonempty character flags, including
`F`. Deciding whether those flags should instead be decoded uniformly
requires a separate compatibility review.

### Cost of synchronized resource orders

The new country update refreshes requests for 27 sectors. Combining
the demand expressions in one Polars operation and removing the temporary
mask from the new result frame reduced the median demand and request
update from 8.736 to 5.114 ms on a 194-row ledger with 356 columns.
For each implementation, time nine alternating rounds of 25 calls using
the first 12 country IDs as the selection. Compare all columns exactly
for five selections (0, 1, 12, 97 and 194) on the original rows, reversed
rows and every other row. All 15 comparisons matched.

The managed 1,826-day run took 426.29 s with the first implementation
and 417.91 s after batching. The earlier version without the new
synchronization took 417.92 s. The two synchronized builds matched all
28 tables exactly at minute 2,629,769, including row order and schema.
The decoded metadata also matched after removing the save timestamp.
These are single headless runs. The shorter operation time does not
predict native frame or command latency.

Without controllers the same five-year fixture took 264.30 s before
batching and 255.40 s afterwards. The country economy portion fell
from 110.23 to 102.59 seconds. The prior run without the demand and
order corrections took 251.49 s, including 96.73 s in country economy.
The two synchronized builds ended with identical aggregate cash.

## Grouped cell orders

The native 1280×720 run selected Afghanistan's Cell A and a newly
created cell with Ctrl. Both entered preparation, returned to Active
after cancellation and entered training through one confirmation.
The installed training form displayed 4 million in charges and
20 million in projected upkeep. The receipt count increased by one.
Repeat with `OPENPOWER_NATIVE_CELLS_ONLY=1` and
`OPENPOWER_NATIVE_CELL_GROUP=1`. Remove the second flag to run the
single-cell case. With `OPENPOWER_NATIVE_CELL_GROUP=2` the client selected
Cell A and Cell B, changed both assignments, waited for deployment,
confirmed preparation, saved, returned to setup and restored on pause.
After execution the first report showed failure for A. Closing it
revealed a failed mission with capture for B. Only A remained in the roster
of those two cells.

In the independent US replay, cells 12341 and 12342 deployed together
and completed preparation. The restored branch first rejected a group
with a foreign cell. Both valid executions produced two reports. The
random stream, reports and all 27 tables matched on the original,
restored and post-execution reload paths. This replay checks the server.
See [group constraints](../spec/05_military_and_covert.md#interactive-covert-operations).

## Single-cell missions

At 1280×720 the installed roster let Afghanistan assign Cell A to Albania.
It spent 40 days in transit, began a 60-day preparation and survived F3,
F10 and Load Checkpoint on pause. Execution dispatched one order. The
receipt and outcome window distinguished a failed mission from a rejected
command. Run the native smoke below with `OPENPOWER_NATIVE_CELLS_ONLY=1`
in a fresh process. The smoke selects a temporary profile.

The US replay in `tests/production_cells.py` raised cereal production from
123,332,515,460.5556 to 123,333,887,079.1487. Reloading before execution
and after the result preserved all 27 tables, schemas, outcome history and
the command random stream. A second attempt to execute was refused.
See [scope and SDK evidence](../spec/05_military_and_covert.md#interactive-covert-operations).

## Market access and investment

The market now settles common markets first, honors embargoes and war
in both passes and shares one purchasing limit across all resources.
In the [installed-world replay](treasury_and_diplomacy.md#commodity-embargo-replay),
an embargo changed India's trade and subsequent budget. Repealing it
before settlement produced the control's resource data. Restoring the
active restriction reproduced all 27 tables after continuation.

The Resources window shows the latest settled global supply and the
current production share. A 1280×720 native run exercised the five
percent increase and checked the retained supply against the snapshot.
The cereal share rose from 0.175585% to 0.184348% before display rounding.
The two-decimal field read 0.18% both times.
Ten local production tests passed. The eight-capture comparison now
matches both keys in bilateral history. At day 344.25 the aggregate
cash gap was +810.503 billion before the IMF revision. Long-term budget
accuracy remains open.

### Private import request and tax

The native 1280×720 check selected the Bahamas in setup and opened
Economy → Resources. Raising the cereal tax from 16.6% to 17.6% left the
ledger intact until Apply. The accepted command changed the rate while
keeping the prior import. At speed five the first clearing updated the
request from 81,347,697 to 81,362,370. Gross delivery filled this order.
The credit was 67,042,592. By day 20 the next country update had moved
the request to 81,413,391 without another delivery. The open window
showed `81.41 M` in Desired and `$-67.0M` in Actual. The player remained
country 12. The native test checks the snapshot on pause while
`tests/production_public_trade.py` samples the exact clearing separately.
See [the longer replay](treasury_and_diplomacy.md#order-timing-through-day-344)
for request consistency at day 344.25.

## IMF and tax response

The [grant diagnostic](treasury_and_diplomacy.md#current-imf-eligibility)
classified 498 of 523 comparable observations correctly. The independent
day-zero replay through day 344.25 reduced the sum of absolute errors
on the combined IMF and foreign aid line from 51.882 to 45.812 billion.
The signed treasury gap remained +808.994 billion. Before the first
settlement a player tax increase changed both the live corruption
estimate and the next IMF grant. Reloading retained both outcomes.

Native checks at 100% and emulated 125% and 150% used the existing
Budget and Economic Health windows. After applying one tax step and
one policy-rate step on pause, the fixed corruption estimate changed
from $11,317,148 to $11,349,279. The projected annual balance changed
from −$735,351,590 to −$734,313,775. Cash stayed at −$550,025,234.

## Voluntary market entry

With 193 foreign administrations and the USA under manual control,
Monaco entered EFTA on day 91. The local replay saved 1,200 pending
minutes immediately before entry. The live and restored paths matched
on all 27 tables through day 97. A third path loaded the same checkpoint
without the new review cursor. On day 97 Monaco's projected diplomatic
expenses were 980,956 with entry versus 676,082 without. Its credited
imports were 87,684,856 versus zero. Exports were unchanged. This is
evidence that the command reached settlement and trade. A single
comparison cannot establish economic balance. Research entry has
synthetic coverage only. See [entry criteria](../spec/06_ai_and_events.md#joining-public-partnerships).

## Joint embargoes

In the installed world, the US invited countries 2 and 142 to join an
economic embargo against country 1. Country 2 refused because its
relations with the target were above −40. Country 142 joined.
A separate weapon embargo from country 86 against the same target
produced a budget refusal from country 2 and acceptance from country 94.

Both sessions saved at 1,200 pending minutes. Each resumed on pause
without the launch flag and produced exactly two replies on crossing
the day boundary. The server added only the consenting seller to
the restricted pairs. At day 16, all 28 tables and aggregate market
availability matched a continuous run after different step partitions.
These comparisons establish deterministic continuation. They do not
measure reference-game decision frequencies.

The 1280×720 native check selected country 1 and opened Politics,
Treaties and the existing participant editor. Country 2 received the
invitation on A. Country 3 became the target on B immediately.
After Resume the player could open the refusal in Mail. It named
the prospective partner, the agreement and the reason. The original
restriction remained active and country 2 was absent from both sides.

## Incoming economic offers

With foreign management enabled, Luxembourg invited the US to a
private economic partnership on day 91. A separate development offer
from Kuwait remained pending. In the native 1280×720 run, viewing the
invitation in Mail sent no command. Accept and Reject each sent one
command in separate runs. Saving, returning to setup and reloading
preserved each outcome and the other invitation. A third run accepted
offer 116 and then used Leave in Treaty Details. The server executed
two commands. Only Luxembourg remained, the agreement was inactive
and reloading the quick save reproduced the entire treaties table.
The [membership tests](../../tests/test_treaty_withdrawal.py) also cover
voluntary exit during suspension on each side. The suspended cases
use synthetic worlds.

Treaty Details showed the US estimate of $119.8 million per year.
At the same economic weights, the difference between active and
declined agreements was $119,791,080.95 for the US and $208,920.24
for Luxembourg. The amount reserved by Luxembourg before consent
matched this second figure within one cent, including after restore.
The pending offer did not change US spending capacity.

A separate controlled test gave the sponsor $100 million of annual
income and two potential $60 million commitments. Before the fix it
could sign both. Now it can sign one, or both with $120 million.
Refusing a pending offer frees that capacity. This is a [planning
safeguard](../spec/06_ai_and_events.md#annual-capacity-for-partnerships).

The installed-world test restored a checkpoint with 1,200 pending
minutes before the offer and a second one before the reply. On day
106 Luxembourg's annual diplomatic expense was 44,202,860 after
acceptance and 43,993,940 after refusal. Production rose in 22 of
27 sectors relative to refusal. The two acceptance runs used different
step partitions and matched on all 27 tables. This comparison covers
one sponsor and one settlement. See the [selection rules](../spec/06_ai_and_events.md#economic-partnership-proposals).

## Treaty replies and bilateral history

The United States sent seven foreign governments seven offers each.
They accepted 22 and refused 27 in the 14.4 replay. Every refusal carried a reason.
The host saved all 49 offers at 1,200 banked minutes. The first review
answered 32 and left 17 for the next day. A second save captured this
queue. Restoring without the launch flag preserved foreign grants.
All 30 tables matched after continuation with different step sizes.

Five governments refused weapon trade on budget grounds and two cited
relations. Canada already supplied the US via an alliance. A diagnostic
replay of the same 49 pending offers changed only the program expense
calculation used by treaty review. The linear formula before commit
`1b10d8f` reproduced the old 27 acceptances. Current spending projections
include inflation and the surcharge above half funding. Four Canadian
offers and one research offer to country 169 changed from acceptance to
refusal. Canada's noble cause refusal changed reason. The
[14.4 scenarios](../capability_verification_matrix.md#144-installed-free-play-scenarios)
also check whether a revised proposal succeeds after refusal.

An earlier separate US replay withdrew from NATO before inviting Canada. It
verified loss of access, consent, payment and delivery without an alliance.
In separate 1280×720 checks Albania right-clicked Aragon and proposed
research cooperation and weapon trade. Spain's refusals showed the expense
limit and treaty name in Mail. Reading either reply sent no additional
order. See [decision rules](../spec/06_ai_and_events.md#replies-to-player-partnerships).

In the longer local capture, the Relations command on the globe showed
20 weekly observations for Albania and Spain. Native telemetry placed the
259 × 39 logical pixel graph below both selectors. The 100-day cell replay
also compared 15 weeks across both reloads. The five-year world fixture
loads the same v7 history from the start. It checks the row count against
the initial 18,721 pairs and the width against the 20-week limit on every
day. The full set of tables occupied an estimated 5,607,151 bytes on day
365 and 5,607,191 on day 1,826. See [data coverage](../spec/04_politics_and_diplomacy.md#bilateral-history).

## Technology trade and continuation

The installed-world check covers 194 countries in both directions for
each pair and all 48 research tracks. All 1,797,216 ranges matched an
independent comparison of whole levels. The ranges contain 522,344
transferable levels in the starting snapshot. After a completed transfer
and a second, pending offer, three days at speed five matched on time
and all 29 tables between a single 1.8-second advance and eighteen
100 ms advances from the restored checkpoint.

In a separate installed session the US offers Afghanistan all of its
transferable research ceilings. Before acceptance, all 19 designs
prepared at the donor's limits (one per type from 2 through 20) are
rejected without changing the catalogue. The identical commands
succeed after acceptance. The recipient owns the 19 new designs, the
country table is unchanged and all designs, offers and research match
after reload. This verifies design registration only. Production still
has its own eligibility rules.

The native probe opens a controlled US offer in Afghanistan's Mail.
Accepting changes only Ground Gun Range to 2, Air Gun Precision to 3
and Nuclear Missile Range to 4 in the 194 × 101 research table. No
cash moves. F3, F10 and Load Checkpoint preserve the research table.
In the existing trade window, the player replaces a level 1 draft
with level 2 on the first track and adds level 1 on the second for
Albania. Sending stores both terms without granting either in advance.
This passed at 1280 × 720 at 100% and emulated 125% and 150%.

Run the [regional native command](#regional-trade-and-continuation) with
`OPENPOWER_NATIVE_INVITATION` set to `technology`. From SP2 run
`python -m pytest -q tests/test_technology_trade.py` for authorization,
stale levels, rollback, ledger compatibility and selector checks, then
`python -m pytest -q -s tests/production_trade_mail.py` for the installed
world. These checks do not establish original game prices or autonomous
offer initiation.

## Foreign trade response queue

The managed US session sends one proposal to each of the other 193
countries. It offers 165 research upgrades and asks the remaining 28
countries for a dollar each. The first 32 replies arrive on day one.
The session then saves, restores with the environment override removed
and continues in two branches. The remaining replies arrive in ledger
order by day seven. There were 160 acceptances and 33 refusals, including
all cash requests. Across eight daily snapshots, time and every table
matched between single 600 ms and six 100 ms advances at speed five.
The final snapshot contained 30 tables. History stayed within 128 rows.
The US never received an AI controller.

Reproduce with `python -m pytest -q -s tests/production_trade_mail.py`.
For the separate queue eligibility regression, run
`python -m pytest -q tests/test_trade_responses.py`. The first 32 offers
target a country without a controller, with revoked authority or marked
inactive. Those offers remain pending. The next 33 eligible offers settle
over two reviews. Only the two trading countries' balances change.

## Regional trade and continuation

The installed-world test compares **2,604** regional prices covering
194 owners with an independent loop that adds each of the 27 resource
outputs in SDK order. Every result matched exactly. The reference is
the SDK computation on the loaded data. No original game executable
was used to confirm its displayed quote.

A controlled offer from Albania exchanges region 50 for Afghan region 2.
The US cash fixture is separate. With Afghanistan under player control,
Mail opens proposal 1, Accept changes both political and military control
and no treasury balance changes. A quick save, exit to setup and reload
preserve all four tables for countries, territories, resources and offers.
The player then offers region 3 for region 2 from the updated country
lists. The new proposal has zero cash on both sides. Ownership stays
unchanged until the other party agrees. Native runs used 1280 × 720 at
100% and emulated 125% and 150%.

Run from the configured engine in a fresh shell for each ratio.

```powershell
$env:OPENPOWER_NATIVE_INVITATION = "regions"
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = "1"
$env:OPENPOWER_NATIVE_SIZE = "1280x720"
$env:OPENPOWER_TEST_PIXEL_RATIO = "1.5"
& .venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

From SP2 run `python -m pytest -q tests/test_region_trade.py tests/test_trade_mail.py tests/test_economy_windows.py`
and `python -m pytest -q -s tests/production_trade_mail.py`. The latter
restores a checkpoint with one accepted and one pending exchange. Three
days at speed five as a single 1.8-second advance and eighteen 100 ms
advances matched on time and all 29 tables. A second sweep pairs each
of the 41 single-region countries with its next neighbor in country ID
order, wrapping once. Each of the 82 resulting capitals belongs to the
territory received. Every swap conserves world population and manpower.

Synthetic checks include a third-party occupation, a stale owner, an
active battle, a pending annexation and a forced failure after military
control changes. The latter restores the tables and control events.
The managed response tests use the documented approximation in
[regional trade](../spec/04_politics_and_diplomacy.md#regional-trade).

On 2026-12-22 the module gates passed 109 fast tests, 2,425 verification
tests and all 59 command families with successful replay and rejection
evidence. Sequential runs of `./quality.ps1 -Mode extended`, `world` and
`pilot` took 90.28, 255.97 and 276.23 seconds respectively. Extended and
world reached day 1,826. The world process reported 194,318,336 bytes
peak working set, and the next day after restore matched every table.
The 730-day fiscal pilot exercised zero, one and ten controllers, with
24 actions for one and 224 for ten. These endurance runs use their own
fixtures. The specific exchange continuation above covers three days.

## Foreign aid initiatives

Run `python -m pytest -qs tests/production_foreign_aid.py tests/production_aid.py`.
The production probe uses the installed world's finances for all
194 countries and advances the next review to the current day. With the
relationship set to 61, country 39 requests aid from player country 40.
With the relationship set to 21, country 40 offers aid to player country
39. Accepting either initiative adds $12,592,500.34 to the recipient's
annual aid receipts at the first settlement and charges the donor the
same contribution. The declined branches pay zero. In both directions
the restored and uninterrupted branches match all 31 tables with
different step sizes.

The group probe sets two relationships to 61. Country 39 asks Botswana
(23) and player country 40. Botswana accepts first and the agreement
settles while the player decides. When the player accepts, each donor
pays $6,296,250.17 annually. When the player declines, Botswana's
contribution is $9,303,403.62 and country 40 pays zero. The uninterrupted
and restored group replays match all 31 tables.

For the native probe, run `tests/native_client_smoke.py` from the engine
directory with the normal SP2 configuration and a fresh profile. Set
`OPENPOWER_NATIVE_INVITATION` to `aid`, `aid_offer` or `aid_group`.
Use `OPENPOWER_NATIVE_MOVEMENT_ONLY=1` and a 1280 × 720 surface. The probe opens the
invitation from Mail, verifies the pending player on side A for a request
or side B for an offer, and runs Accept and Reject on separate reloads.
Each answer persists after F3 and F10. The fixtures control the
relationship between the parties.

Run the three scenarios in sequence with
`python tests/run_native_audit.py --cases aid_request aid_offer aid_group --size 1280x720`.

### Donor withdrawal

The installed-world withdrawal probe activates treaty 115 and lets its
first annual payment settle. Country 40 pays $12,592,500.34. The fixture
sets the relationship with player country 39 to −50 and brings the next
membership review to the current day. The donor leaves, its contribution
falls to zero at settlement and Mail records one notice. The uninterrupted
and restored replays match all 31 tables. Run
`python -m pytest -qs tests/production_foreign_aid.py -k withdrawal`.

With the same fixture,
`python tests/run_native_audit.py --cases aid_departure --size 1280x720`
resumes through the scheduled review, pauses, opens the withdrawal notice
and compares the treaty and Mail after saving and loading.

The installed-world Greece replay also exercised imported aid without a
controlled relationship change. On the first membership review, 25
donors left treaty 67 and nine left treaty 71. The Mail list retained the
three other membership notices from the same review. The native probe
scrolled to the alliance notice and verified it after reload.

In the separate five-year run with country 1 under manual control,
country 128 requested aid from country 172. The agreement was active
by day 1,710 and remained active on day 1,826. All 36 world tables
matched after the final restore. Reproduce with
`OPENPOWER_MANAGED_DAYS=1826` and `python -m pytest -qs tests/managed_world.py`.

In a separate 730-day run at SP2 `4a284519`, Romania (141) offered
aid to Germany (68) using their simulated relationship. Treaty 121 was
active by day 720, and Romania's annual contribution was $134,032,303.89
in the final checkpoint. All 36 tables matched on the restored
continuation. Use `OPENPOWER_MANAGED_DAYS=730` with the same test.

## Incoming cash proposals

From the engine with SP2 configured, run the isolated mail scenario at
1280 × 720 with pixel ratios 1, 1.25 and 1.5 in separate processes.

```powershell
$env:OPENPOWER_NATIVE_INVITATION = "trade"
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = "1"
$env:OPENPOWER_NATIVE_SIZE = "1280x720"
$env:OPENPOWER_TEST_PIXEL_RATIO = "1.5"
& .venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

The fixture submits two proposals through the server handler against
the installed day-zero world before binding the US player. No account
is seeded or adjusted. Luxembourg offers $123,456,789 for $123,432,100
in the second proposal. Mail opens that ID with both full amounts visible.
Viewing submits no command. Accept transfers $24,689 net to the US.
Reject from the same checkpoint changes no balance. Each answer produces
one receipt. The test compares the entire countries and offers tables
before and after F3, F10 and reload. The first offer stays pending.
The fixture exercises delivery and consent independently of AI initiation.

Run `python -m pytest -q tests/test_trade_mail.py` from the module for
the 48 direction, expiry and status combinations, including same-minute
expiry. The tests also cover deletion, foreign inspection, double clicks
and stale links to withdrawn, missing or reassigned offers.

## Bilateral cash entry and review

At 1684 × 1031 with emulated 150% scaling the old cash editor sent
123,456,792 and 87,654,320 when the player entered 123,456,789 and
87,654,321. The native regression types both numbers, removes an extra
item, checks both totals, sends the proposal and compares the exact
amounts in the server snapshot. It reopens the pending offer through
the trade ledger, withdraws it and reopens the withdrawn record. Draft
changes and inspection issue no commands. The two actions each require
a receipt. No money changes hands in this check.

The cash arrows also repeat while held. Their initial step is one
million and the repeat step grows to ten million after ten repeats.
The test held the increase control from $7 to $21,000,007 at 1440 × 900
and at 1684 × 1031 with emulated 150% scaling. Both runs checked stability
after release, then ran the ordinary send and withdraw workflow. The
values stay in whole dollars throughout the edit. Only the proposal and
withdrawal submit trade commands.

From the engine with SP2 configured, use an isolated smoke session.

```powershell
$env:OPENPOWER_NATIVE_TRADE_ONLY = "1"
$env:OPENPOWER_NATIVE_SIZE = "1684x1031"
$env:OPENPOWER_TEST_PIXEL_RATIO = "1.5"
& .venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

From the module run `python tests/audit_ui_layouts.py` and
`python -m pytest -q tests/test_economy_windows.py tests/test_economy_orders.py tests/test_trade_responses.py tests/test_partnership_responses.py`.
The draft sweep covers each side immediately below, at and above powers
of two through the server's exact integer limit. Settlement, foreign
responses and expiry have separate tests.

## Treaty eligibility and pressure

The installed day-zero world supplies the countries, designs and units.
The fixture stages a pending access treaty between Ukraine and Russia
with Canada and Italy as sponsors through server actions. The US player
inspects the offer and scrolls from AFG to ZWE without issuing a command.
Sponsoring raises the displayed share of world unit value from 3.8% to
37.6%. Withdrawing restores 3.8%. Each action produces one receipt. The
test saves, exits to setup and reloads after each change, checks the
entire treaty table and verifies that no membership changed. It recomputes
the shares independently from quantities and design costs. This checks
the presentation and persistence of sponsorship. It does not measure
the effect of pressure on a foreign government's decision.

From the module, run `python tests/audit_ui_layouts.py` and
`python -m pytest -q tests/test_treaty_rows.py tests/test_treaty_participants.py tests/test_treaty_withdrawal.py`.
The list test covers each cardinality from zero to 194, including repeated
codes. Run the native check from the engine with the SP2 module configured.
Repeat with pixel ratios 1, 1.25 and 1.5 at 1280 × 720. The latter two
ratios emulate scaling. The smoke uses an isolated profile.

```powershell
$env:OPENPOWER_NATIVE_INVITATION = "pressure"
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = "1"
$env:OPENPOWER_NATIVE_SIZE = "1280x720"
$env:OPENPOWER_TEST_PIXEL_RATIO = "1.5"
& .venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

## Treaty text and membership

`python tests/run_native_audit.py --cases treaty_participants treaty`
checks participant editing and confirmation in isolated native profiles.
The participant audit scrolls the available countries in an economic
aid draft and exercises all six transfer buttons with a row reached by
scrolling. Applying edits updates the proposal summary. After removing
the final invitee, Apply saves the empty list and Confirm stays disabled.
The SDK's Apply handler in `sp2_add_remove_window.cpp` copies both draft
lists even when the invited side is empty.

Run `python tests/audit_ui_layouts.py` and
`python -m pytest -q tests/test_treaty_descriptions.py tests/test_treaty_participants.py tests/test_debt_assumption.py`
from the module environment. The audit matches 60 paths in Treaty_Details_Window
and checks both participant row templates in the installed GML. The tests
exercise all 17 saved type IDs, escaped line breaks, immutable snapshot data,
missing labels, an odd last member and distinct statuses.

From the engine, run each native pass separately with a temporary profile.

```powershell
$python = (Resolve-Path .venv/Scripts/python.exe).Path
$env:OPENPOWER_NATIVE_SIZE = '1280x720'
$env:OPENPOWER_NATIVE_TREATY_ONLY = '1'
try {
    foreach ($ratio in '1', '1.25', '1.5') {
        $env:OPENPOWER_TEST_PIXEL_RATIO = $ratio
        $env:OPENPOWER_NATIVE_TREATY_TEXT = '0'
        & $python ../OpenPower-SP2/tests/native_client_smoke.py
        if ($LASTEXITCODE) { throw 'treaty creation' }
        if ($ratio -eq '1.25') { continue }
        $env:OPENPOWER_NATIVE_TREATY_TEXT = '1'
        & $python ../OpenPower-SP2/tests/native_client_smoke.py
        if ($LASTEXITCODE) { throw 'treaty descriptions' }
    }
} finally {
    Remove-Item Env:OPENPOWER_NATIVE_SIZE,Env:OPENPOWER_NATIVE_TREATY_ONLY,Env:OPENPOWER_NATIVE_TREATY_TEXT,Env:OPENPOWER_TEST_PIXEL_RATIO
}
```

At all three ratios the native client opened New, edited participants
and submitted an economic partnership. The receipt and snapshot showed
one active member and one pending invitation. At 100% and emulated 150%,
the keyboard sweep selected all 17 types. Each displayed the corresponding
installed text, using a single 283-pixel list or two lists of 141 and
140 logical pixels. Dragging the economic aid scrollbar exposed the last
line. The next type started at the top. Reading the descriptions issued
no commands. The [alliance replay](#foreign-alliance-check) also checked
the active and pending codes and statuses in the invitation before each
response and preserved the resulting membership after a reload.

The screen data comes from the installed English table. Earlier checkpoints
without this metadata retain the live summary. Descriptions do not verify
numerical effects. Physical HiDPI remains untested.

## Foreign withdrawals and passage

In a new managed day-zero world with Greece under manual control,
Turkey and Greece belonged to treaty 1. Their relation was about −22.90
at the first 90-day review. On the next settlement Turkey left NATO.
Greece and 17 other members remained. Both directions of allied passage
ended. This run did not edit relations, the roster or the review clock.
Two branches across the review compared tables and globals after each
day, one using six smaller advances. The NATO notice appeared once.
Two other withdrawals affected the same player. Countries 84 and 184
left treaties 48 and 65 respectively. Each notice matched a separate
membership change. Both branches agreed across 31 tables.
This is a simulated outcome under the [membership rules](../spec/06_ai_and_events.md#reviewing-current-memberships).
The timing and the country's decision have not been independently
observed in the original game.

A separate opening sweep moved only the membership deadline to the
starting cursor. It checked 73 active agreements covering 2,707 active
and four suspended memberships. An independent calculation over the
original bilateral scores found exactly the same three departures.
The sweep compares this data set. Single-precision threshold behavior
is tested separately on controlled scores.

Run `python -m pytest -qs tests/production_alliance.py tests/production_membership.py`
from the module with the installed world. To exercise the client, set
`OPENPOWER_NATIVE_INVITATION=departure` when running
`tests/native_client_smoke.py` from the engine. It creates an isolated
profile, loads the pre-review save, resumes, pauses, opens the personal
notice, then uses F3 and F10 and reloads the new checkpoint.

## Five years with Greece under manual control

A local headless run continued the same unedited opening world with
193 foreign administrations. At day 1,826 the world contained 208 treaties
(200 active), 133 war records and 165 election records. These counts
include past events. The fiscal diagnostics showed 11,731 reviews and
1,237 accepted changes with no rejected fiscal changes. These are counts
of simulated behavior. They do not establish credible frequencies.

Every 90 days from day 90 through 1,800 and again on day 1,826, save the
running world, load on pause, resume and cross one day using six 100 ms
steps on the uninterrupted branch and one 600 ms batch on the restored
branch. Use speed five. Compare the game clock, all globals and every
table, then continue the uninterrupted branch. All 21 comparisons passed.
The controller registry excluded the player. The player's income tax
and spending ratios matched the day-90 values at every sample. The
personal response history stayed within 128 entries.

The local run took 1,159 seconds with four Polars threads, including
loading, validation, saves and replay. Estimated table size rose from
15.35 MiB on day 90 to 16.20 MiB on day 1,826. This excludes process
and graphics memory. The interval from day 1,440 to 1,530 took 104 seconds.
The next three intervals took 52, 62 and 60 seconds. Profile the slower
interval and measure command latency independently.

For reproduction on this workstation, the external verification folder
`%LOCALAPPDATA%/OpenPower/Verification/ForeignMembership-20261222`
contains `final-greece.py` and `final-greece.log`. Use the module test
environment with the engine, module root, modules and tests directories
on PYTHONPATH. The script creates a temporary profile and uses
`tests/production_alliance.py::prepare_departure`.

## Foreign alliance check

On the installed day-zero world, the USA left treaty 1 through the
normal treaty command. No relations, eligibility or rank values were
edited. The next [membership review](../spec/06_ai_and_events.md#foreign-alliances)
on day 91 produced a private British proposal. The USA retained control
of the response. A save 240 game minutes before the daily settlement
reproduced the invitation. The branches matched all 29 tables and globals
at the invitation and through four more days following acceptance.

In the 1280×720 native client, Mail opened Treaty Details without changing
membership. Three runs from the same pending save exercised acceptance,
acceptance followed by withdrawal, and refusal. Each reply produced
one receipt and the expected roster survived F3, F10 and reload.
Before acceptance, neither country gained passage through this offer.

The public-entry sweep used 193 foreign applicants from the installation.
Each case started with an independently restored state and a staged public
agreement with two members. At relations 60 and 59.99, no country joined.
At 60 with both members, 190 joined and three governments in anarchy
abstained. These are controlled checks of eligibility and player authority.
They do not measure how often new relationships develop.

A separate 1,826-day run used the installed 2001 starting state, player 1
and 193 managed countries. No alliance was staged. The day-1,080 sample
had no new alliance. By day 1,170 countries 142 and 181 had formed private
alliance 152. The final save contained both as active members and no
outstanding invitation. Reloading it verified movement permission in both
directions. This is an observation of simulated behavior in one world.
The military ranking and review frequency still require validation.

Run the following in the engine directory with the normal SP2 module
paths. The tests create temporary profiles.

```powershell
$python = (Resolve-Path .venv/Scripts/python.exe).Path
& $python -m pytest -qs ../OpenPower-SP2/tests/production_alliance.py ../OpenPower-SP2/tests/test_alliance_policy.py
if ($LASTEXITCODE) { throw 'alliance checks' }
$env:OPENPOWER_NATIVE_SIZE = '1280x720'
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = '1'
$env:OPENPOWER_NATIVE_INVITATION = 'alliance'
try {
    & $python ../OpenPower-SP2/tests/native_client_smoke.py
    if ($LASTEXITCODE) { throw 'alliance invitation' }
} finally {
    Remove-Item Env:OPENPOWER_NATIVE_INVITATION,Env:OPENPOWER_NATIVE_MOVEMENT_ONLY,Env:OPENPOWER_NATIVE_SIZE
}
```

## Third-country reactions

Run `python -m pytest -qs tests/test_declaration_relations.py tests/production_declaration_relations.py tests/production_intervention.py`
in the SP2 environment with the installed world. The matrix rotates the
target once per attacker, then compares all other countries with an
independent scalar calculation. Of 37,248 observations, 37,056 matched
the SDK calculation exactly. The remaining 192 had no known leader and
kept their existing values. A Float32 reciprocal differed for rank 17
in the first run. Rounding the quotient before squaring corrected the
difference. All 194 rank weights have separate regression coverage.

In the original Albania versus US setup, Canada now joins at declaration.
The attempted second declaration against Canada is rejected. In a separate
run against country 80, the first conflict stayed bilateral until a second
declaration and separate peace. Eighteen foreign countries joined the
defense during their own reviews, Canada at minute 4,649. The control
without a second conflict remained bilateral through that review.

## Foreign declaration check

Player 131 started an installed world with 193 managed foreign countries.
The test issued no war orders and made no changes to relations or forces
before the declarations. After 95 days and 1,200 pending minutes at speed
five it saved, restored and compared two step partitions through day 109.
Country 184 declared against 84 on day 96. Countries 81 and 86 declared
against 131 and 168 respectively on day 104. The player received a notice,
rejected an attempt to act as the foreign principal and withdrew the
defensive peace request under their own authority. Time, globals and all
31 tables matched. A separate branch without the new review clock stayed
at peace through the same initial decisions.

At 1280 × 720 the native check resumed as Pakistan, received India's
declaration and opened it through Mail and Generic Message. Inspecting
War List issued no command. Choosing War for the defending side withdrew
only Pakistan's peace position. One server receipt arrived and the other
two wars were unchanged.

An additional sweep restored a separate world for each of 193 possible
initiators against player 2. It staged one turn and one relation at −60
and again at −60.01, retaining the installed armed forces, government,
alliances and player grants. No country declared at equality. At the lower
score 88 passed all eligibility checks and issued exactly one notice each.
The other 105 stayed out. The 386 cases isolate the strict threshold.

The [decision rules](../spec/06_ai_and_events.md#foreign-declarations)
permit foreign partners to join an opening declaration. The coalition
tests use controlled inputs. The installed run establishes autonomous
initiation and player authority, not the frequency of joint declarations.

Run from the engine directory with the SP2 module paths configured and
the default local source selected. Use a fresh shell for the native test.

```powershell
$python = (Resolve-Path .venv/Scripts/python.exe).Path
& $python -m pytest -qs ../OpenPower-SP2/tests/production_conflict.py ../OpenPower-SP2/tests/test_conflict_review.py
if ($LASTEXITCODE) { throw 'foreign declarations' }
$env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = '1'
$env:OPENPOWER_NATIVE_SIZE = '1280x720'
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = '1'
$env:OPENPOWER_NATIVE_PEACE = 'declaration'
try {
    & $python ../OpenPower-SP2/tests/native_client_smoke.py
    if ($LASTEXITCODE) { throw 'native declaration' }
} finally {
    Remove-Item Env:OPENPOWER_SP2_FOREIGN_MANAGEMENT,Env:OPENPOWER_NATIVE_SIZE,Env:OPENPOWER_NATIVE_MOVEMENT_ONLY,Env:OPENPOWER_NATIVE_PEACE
}
```

## Public news check

The [existing Event_Log](../spec/native_client.md#public-event-log)
showed three declarations while playing Pakistan. Switching off military
news hid the three rows. Restoring the filter and selecting USA → Iraq
focused the US capital. Mail still contained India's declaration against
the player. The subsequent defensive toggle issued one order.

A separate 1280 × 720 run used Albania and the first election of a
fresh unmanaged world. The restored news row showed the Democratic
Revolutionary Party winning in Panama on 2001-11-27. The political
filter hid and restored the row. Go to event focused the recorded
capital. Both checks preserved the selection, principal and receipt
count during navigation.

The installed five-year check recorded all 165 election outcomes with
resolvable party names and coordinates. There were five declarations and
five ceasefires. All 24 continuation comparisons included the public
war history and election records. The migration check in
`tests/test_election_records.py` appends a new result to a five-column
history and verifies that the older entry never acquires a guessed name
or location.

On a copy of the final checkpoint the feed showed the latest 50
elections and ten war reports. Both category filters removed their
corresponding records. An additional replay from a pre-change day-95
save compared days 104, 120, 150, 180, 270, 295, 315, 360 and 430.
The new run used six 0.1 s steps per day and restored each checkpoint.
The previous run used one 0.6 s advance. The comparisons covered time,
system state, determinism, pre-existing globals and every original table
column. The new war history and three new election metadata columns were
checked separately. These are OpenPower continuation checks, not a
comparison to a second run of the original title.

Use the [declaration commands](#foreign-declaration-check) for the
military case. Run the political case in a fresh engine shell without
a source override or foreign management.

```powershell
$python = (Resolve-Path .venv/Scripts/python.exe).Path
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = '1'
$env:OPENPOWER_NATIVE_EVENTS_ONLY = 'election'
$env:OPENPOWER_NATIVE_SIZE = '1280x720'
try {
    & $python ../OpenPower-SP2/tests/native_client_smoke.py
    if ($LASTEXITCODE) { throw 'native election news' }
} finally {
    Remove-Item Env:OPENPOWER_NATIVE_MOVEMENT_ONLY,Env:OPENPOWER_NATIVE_EVENTS_ONLY,Env:OPENPOWER_NATIVE_SIZE
}
```

## Fleet check

Run `python -m pytest -qs tests/production_naval.py::test_all_visible_map_groups_match_the_installed_rosters`
in the module environment. Inspecting all 194 countries produced 1,591
distinct deployed groups, including 1,353 with more than one category.
An independent tally over the installed rosters matched every total
and branch breakdown. Fleet 1463 had nine ships. Previously the globe
assigned all nine to infantry because the marker carried only a total.
The additional counts come from the visible group's snapshot and
do not grant control over any foreign group.

The native fleet tests below check the selected marker's projected
composition and the actual rows used by the existing I/G/N/A plate.
They compare displayed stack counters with flag, plate and other counter
rectangles. The isolated fleet selection showed one counter over five
projected flags. The two-encounter view showed 13 counters for 278 flags.
Counters without adjacent space are omitted. Of the 278 projected flags,
266 had centers inside the viewport. All 266 returned the intended group
from the renderer's pointer lookup. The native input sequence selected the
fleet, opened the second battle and ordered only its own fleet to retreat.

Run `python -m pytest -qs tests/production_map_picking.py` from the module
with the same environment. The sweep inspects 194 countries as Albania,
centers the camera on a deployed group, then checks five camera distances
at 1280×720 and 1920×1080. All 1,591 distinct groups were seen. All 21,438
in-frame center lookups matched their displayed group. These are geometry
checks. They exclude HUD interception and offscreen centers. The renderer
tries to leave five pixels square around each target. Flags can still
overlap when densely packed. An artificial union of all countries' markers
at world zoom exhausted the available space. Zoom in to separate them.

On the installed world, the 1280×720 native client selected Albanian
fleet 1463. Move selected water vertices 3809 and 3989. Dragging the
marker changed the route to end at 3916. After readiness the marker
arrived at longitude 9.66796875 and latitude 37.4853515625. The
separate production test saved halfway through day ten, compared all
29 tables after a four-leg passage, then joined fleet 1464 after three
more legs. All three unit records survived. The shared menu and server
also have synthetic coverage for a split, a local meeting and a receiver
that leaves before arrival. See
[travel assumptions](../spec/05_military_and_covert.md#fleet-movement).

In a separate 1280×720 native session, selection stayed on Albanian
fleet 1463 through inspection of Italy. Right-clicking 1543 offered
Attack and Move. Expanding Thematic Maps and Resource Production made
no journal entry. Selecting Cereals updated the regional colors and
legend. The selection and target stayed unchanged. Reopening the fleet
menu before Attack matters when the third menu opens over the first.
Attack returned a receipt naming the two fleets.
The server established war, assigned a five-leg route and published a
local naval arena. Battle_Window showed Oceanic Battle. At emulated
150% the original width had placed both Exit and Retreat outside the
visible frame. The width fit now keeps the strategy picker, Exit and
Retreat visible. Closing the encounter sent no order. After reopening
the same marker, Retreat set the Albanian positions to withdrawing in
the next snapshot. Physical HiDPI remains unverified.

The headless installed-world test saved during the encounter on day 24.
After restoration, both branches took casualties by day 60 and withdrew
on day 73. All 32 tables matched. The other Albanian fleet and territorial
control remained unchanged. These observations cover
[discrete fleet contact](../spec/05_military_and_covert.md#fleet-contact).

The [managed fleet response](../spec/05_military_and_covert.md#managed-fleet-response)
check keeps a controlled existing bilateral war between Albania and Italy.
On day 7 Italy assigned fleet 1543 to the more valuable
Albanian fleet 1464 and fleet 1542 to 1463. They arrived on days 27 and
31. The two arena IDs and rosters remained distinct. The day-7 save
comparison matched 29 tables. Continued and restored sessions agreed
across 32 tables on days 27, 31 and 60. The day-60 result reflects no
manual retreat order.

After a fresh declaration against Italy, 18 other countries volunteered
to defend it. By day 7 coalition fleets 1477 and 1491 had committed to
Albanian targets. Italy kept its own two fleets out of the duplicate
assignments. By day 60 fleet 1609 had reinforced the first of two
encounters. Both continuations matched 32 tables at that point.

A local planner benchmark used a five-year checkpoint, a synthetic war
between countries 2 and 87, one scheduled defender and a no-op order
sink. In 11 timed calls after warm-up, median contact discovery on
147,264 edges fell from 60.06 to 6.97 ms. All 2,464 neighbor sets
matched. Force aggregation fell from 19.74 to 4.32 ms and the complete
planner call from 84.86 to 15.18 ms. These timings exclude order
execution, the rest of the simulation day and the client.

In the native run the treaty window remained open during the first
contacts. Closing Treaty Details exposed both markers. The renderer
reserves flag, stack badge and selected unit card rectangles when
placing battle labels. The check tests both full label rectangles
against the current unit overlay. Retreat in the second encounter
affected only Albanian fleet 1464. Fleet 1463 and both foreign fleets
kept their orders.

A separate installed route sent Greek fleet 1529 to water vertex 4218.
At peace it arrived on day 8. With a player declaration against Libya,
it met fleet 1553 on day 7, despite both ends being outside combat range.
Restoring on day 6 reproduced all 31 tables at contact. The geometry
test checks 108,042 directed water links with opposite tracks under
three time partitions. It includes the four links that span exactly
180 degrees of longitude. A separate 20,000-course test checks exact
contact coordinates when the clock splits an oblique passage.
The [contact model](../spec/05_military_and_covert.md#fleet-contact)
approximates the instant of engagement by closest approach.

The [offshore command](../spec/05_military_and_covert.md#offshore-orders)
was tested from the native region menu at 1280×720. Selecting USA
fleet 1619 and issuing **Bombard region** on region 1338 produced one
accepted order. The installed headless test reached its position on day
8 and first changed the region on day 9. Cancellation and peace before
the first pass both prevented damage. Restores in transit and after
the first pass matched all 29 tables and global state through day 14.

A second test plays the Bahamas with foreign management enabled. The
fixture starts an existing war on the server. The US planner selected
fleet 1616 and region 220 on day 16. It arrived on day 28. On day 29,
infrastructure was 0.990770 with the order and 0.998624 in a control
branch that cancelled on arrival. The next planner review preserved the
single assignment. A day-16 restore matched all 30 tables and global
state at each day boundary through day 33.

Run from the engine directory with the local installation available.
The production test uses a temporary profile and the native script isolates
its own input and data.

```powershell
$python = (Resolve-Path .venv/Scripts/python.exe).Path
$env:PYTHONPATH = "$PWD;$PWD/../OpenPower-SP2;$PWD/../OpenPower-SP2/modules"
& $python -m pytest -qs ../OpenPower-SP2/tests/production_naval.py ../OpenPower-SP2/tests/production_offshore.py ../OpenPower-SP2/tests/test_naval_routes.py ../OpenPower-SP2/tests/test_fleet_contact.py ../OpenPower-SP2/tests/test_fleet_planner.py
if ($LASTEXITCODE) { throw 'fleet routes' }
$env:OPENPOWER_NATIVE_SIZE = '1280x720'
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = '1'
$env:OPENPOWER_NATIVE_FLEET = '1'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'native fleet' }
$env:OPENPOWER_NATIVE_FLEET_ATTACK = '1'
foreach ($ratio in @('1', '1.25', '1.5')) {
    $env:OPENPOWER_TEST_PIXEL_RATIO = $ratio
    & $python ../OpenPower-SP2/tests/native_client_smoke.py
    if ($LASTEXITCODE) { throw "native fleet attack at $ratio" }
}
Remove-Item Env:OPENPOWER_TEST_PIXEL_RATIO
$env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = '1'
$env:OPENPOWER_NATIVE_FLEET_RESPONSE = '1'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'native fleet response' }
Remove-Item Env:OPENPOWER_NATIVE_FLEET_RESPONSE,Env:OPENPOWER_SP2_FOREIGN_MANAGEMENT
Remove-Item Env:OPENPOWER_NATIVE_FLEET_ATTACK
Remove-Item Env:OPENPOWER_NATIVE_FLEET
$env:OPENPOWER_NATIVE_OFFSHORE = '1'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'native offshore order' }
Remove-Item Env:OPENPOWER_NATIVE_MOVEMENT_ONLY,Env:OPENPOWER_NATIVE_OFFSHORE,Env:OPENPOWER_NATIVE_SIZE
```

## Evidence

With foreign management enabled on a new game as the USA, Kuwait
offered a development partnership after the first complete day. No
scripted proposal or player adviser was used. A checkpoint five steps
into the first day reproduced the invitation. Through day eight the
replay matched all 25 tables, the review minute, controllers and clock.
Accepting gave Kuwait an HDI of 0.66186627, compared with 0.66186317
after refusal. The two runs test the direction and size of this local
effect. They do not establish overall balance.

In an Austrian game the active European Space Agency treaty increased
day-one ground speed research to 4.00114978. Withdrawing before advancing
gave 4.00091311. Cutting research to zero held the level at 4.00013161
and restoring the ratio to 50% resumed progress. All 25 tables matched
after replaying the first day from a checkpoint. See the
[funding model](../spec/05_military_and_covert.md#research-funding-and-partnerships).

In Unit Production the player can choose a willing allied or weapons-trade
supplier, inspect a design, place an order and cancel the unshipped balance.
The acceptance toggle controls incoming orders independently. The native
Israel–USA check selected the M101, observed a charge of 412,500 and a
supplier credit of 82,500, then cancelled for 297,000. In a separate
production-world test, the order arrived in reserve group 1711 on day
16. A reload on day three matched all 28 tables and the clock after
delivery. The estimate assumes no competing orders. A separate native
Afghanistan run placed domestic infantry on hold, resumed at high priority
and cancelled through the existing queue row. The first two actions
preserved both cash and population. Cancellation restored manpower and
90% of the base cost. Older checkpoints
without the saved acceptance flag have no foreign builder list.

The separate managed US fixture left NATO and saved a private weapon
trade invitation. The server blocked an order while acceptance was
pending. In the native client the player loaded this save, resumed time
and selected Canada after its reply. One ADATS cost 8,375,000 and
credited Canada 1,675,000. The queue cleared on delivery to US reserve
1809. In a separate headless run, reloading after three production days
matched all 29 tables and the clock after delivery on production day 26.
The fractional queue age at the checkpoint was one binary64 step below
three days. The game clock advanced exactly 4,320 minutes and the saved
queue matched without rounding.

In Afghanistan's Resources window, closing the five checked options left
cash unchanged. Reopening and applying +5% to cereals raised annual output
from $1,601,004,968.52 to $1,681,055,216.94. The server charged
$80,050,248.43 once. The automatic cereal import request fell from
590,429,345 to 510,380,145 on pause. Base GDP reached 22,633,864,634
and the most recent fill stayed unchanged. The [estimate](../spec/03_economy_and_budget.md#player-investment-in-production)
uses the OpenPower price assumption. The installed-world replay compared
27 sectors for 194 producers and matched all 26 tables immediately after
load and after 16 days with different advancement intervals. Both
1280 × 720 at 100% and a 1684 × 1031 framebuffer at emulated 150%
produced the same amounts. The window manager constrained the requested
1920 × 1080 viewport. Physical HiDPI remains unverified.

For the corrected v7 roster start a fresh world from the installed save.
Older checkpoints can contain a mixture of aggregate hit points and unit
counts. They keep the stored roster and annual readiness quote on load.
See [the comparison with saved upkeep](../spec/05_military_and_covert.md#imported-unit-strength).

With OPENPOWER_NATIVE_SLOTS_ONLY=1, tests/native_client_smoke.py uses the
F3 key, the Save button and F4 in a temporary profile. The 1280×720 run
created Київ 01, cancelled and confirmed replacement in separate steps,
checked the quick slot and restored both speeds on pause.

The separate war check cancels a draft, declares against Spain as
Albania, saves with F3 and uses F4 to replace the running session.
It compares all war rows and the player before accepting peace through
the original War List. The server receipt and the resulting two peace
positions are checked separately. The exact activation timing in the
original game remains [unverified](../spec/05_military_and_covert.md#war-participation-and-peace).

The managed peace check loads a temporary war declared by Cyprus against
Turkey through a server fixture. As Turkey, select War to withdraw initial
consent. Resume at speed five and wait for the scheduled foreign offer.
Pause, open the first Mail item, dismiss the detail and confirm the war
is still active. Peace in War List must close it with one player order.
The five captures are CONTINUE_WAR, FOREIGN_OFFER, PEACE_MAIL, PEACE_MESSAGE
and MUTUAL_PEACE. The reverse headless run starts with Turkey as attacker
and verifies a change of position after liberation.

For a defensive battle, enable foreign management for a fresh Albanian
game. Select group 7. Right-click Ipiros (878), choose Move and cancel
the declaration, then repeat and confirm. Resume at speed five. Greece
revokes consent on loss of control. Its group 493 reaches Ipiros on day
28 in the installed test. With time running, click the Ipiros battle
marker on the globe. Use Retreat in Battle_Window. Verify both naval
battles keep their orders. Close the result and pause from the globe.
At 1280 × 720 the battle window covers the hourglass. If paused, close
the window to resume from the globe and select the same marker again.
Check the two control reports in Event_Log. Select the recovery and use
btnGoto. Inspection must leave the player and command count unchanged.
The captures are ATTACK_CONFIRM, COUNTERATTACK, DEFENSE_SUMMARY and
DEFENSE_EVENTS. See [field defense](../spec/05_military_and_covert.md#managed-field-defense).

The third-country recovery test runs without foreign management. It uses
the initial political and military split in region 1090. A temporary
Jordan session issues two field orders one day apart. Both groups enter
on day 6. Save during combat and reload on pause. Click the battle label,
verify Retreat and close the participant window. Resume at speed four and
reopen the battle from the same marker. The day 45 result identifies country 90 as the
winner. The military event identifies country 66 as the restored owner.
Select that row and press Go to. The camera centers on the region without
a selection or principal change. Captures are RELIEF_BATTLE, RELIEF_RESULT,
RELIEF_NEWS and RELIEF_REGION. At the overview zoom several markers
overlap. The battle label remains selectable. With the drag probe enabled,
the native client picked 617, 682 and 684 separately at three zoom levels.
This does not cover every neighboring group.

A second fixture starts the attack before selecting country 66 as the
observer. On day six, click the battle label. Battle_Info_Window shows
defending ISR and attacking JOR with live quantities. Closing the window
leaves the principal and command count unchanged. See BATTLE_CONTACT,
BATTLE_PLAYER and BATTLE_OBSERVER.

The observer check builds a temporary checkpoint in a separate process.
It uses the installed world with one test declaration by Afghanistan
against Spain before selecting Albania. Two fresh loads let Albania join
each side independently. Both retain the same principals and opinions.
All four position controls remain disabled for the joining player.
This is an arranged conflict, not an observation of autonomous declarations.

The earlier serial regression run passed the extended and world
checks for 1,826 days each. The world fixture scheduled 21,911 turns in
417.7 seconds of simulation time on this workstation. The process working
set at days 30, 365 and 1,826 was approximately 123, 147 and 152 MiB.
Checkpoints at those dates matched the next uninterrupted day across
all expected tables. The fixture's aggregate cash fell from −5.20 trillion
at day 30 to −17.75 trillion at day 1,826. This projection still needs
economic validation. It is distinct from the interactive BYOD session.
The 730-day pilot cases exercised zero, one and ten administrations,
with 0, 24 and 224 reviews. These runs cover general progression and
fiscal behavior. The separate native and synthetic cases above exercise war.

At 1280×720 Albania's player opened Thematic Maps → Resource Production
on Aragon and switched between the first and last of 27 resources.
Both GPU readbacks covered 2,604
territories. Alliance, access, economic aid and economic partnership
opened drafts without sending an order. Relations opened for Spain.
Right-clicking selected group 7
above another territory showed its own Change status menu. Ready took
four days in the receipt, Park cancelled it, and Fortify reached Ready
then Fortified in six days without movement. The HUD popup uses the
engine's menu controls. The old client's Units Visibility and Tools
branches are absent from this SP2 menu.

The same isolated run opened Empire for Spain and selected Denmark via
the legend. Both overlays matched all 2,604 GPU lookup entries while
Albania remained the player. The diagnostic checks the alpha byte too.
The normal overlay uses 200 to avoid the shader's bright selection tint.
Pending annexations use the server's regional timers. The Kyrenia check
compares Empire before and after regions 534 and 535 change owner.

The [strategic inventory](../spec/05_military_and_covert.md#strategic-inventory)
check found 2,604 ground and 1,812 submarine records across six countries.
Each of the eight captures linked the latter to twelve units. The native
Nuclear Strength menu showed six ranks. The GPU check verified all 2,604
territory colors including transparent areas. Selecting the US flag kept
Albania as player. A separate US session rejected disbanding an attached
carrier and unsupported strategic orders. All 25 tables matched after
restore on each day from zero through seven. The roster is available in
new worlds. Earlier checkpoints retain their original data.

After the roster change the default native smoke opened all 36 registered
panels at 1280 × 720. The budget checkpoint restored on pause. A subsequent
movement order and nine in-game days reached 2001-01-10 06:50 with foreign
management off. Over 120 samples following 30 warmup frames, the median
frame interval was 16.882 ms and the 95th percentile was 30.706 ms. These
frame timings cover the initial map interaction only.

The group popup now supports Deselect (101101) and Split (102094).
The split check picked group 7, cleared the selection, cancelled an
equal split and used both transfer arrows on stack 41. Applying the
draft sent three of twelve vehicles to a new Ready group. The installed
world test separately split all nine rows. The combined roster retained
7,303 units and 64,915 HP across training levels. All 25 tables matched
on days 0, 1 and 7 after restoring. See the
[health and upkeep rules](../spec/05_military_and_covert.md#splitting-a-group).

Run `python -m pytest -qs tests/production_alliance.py tests/test_war_reactions.py`
in SP2. After leaving agreement 1 Canada proposed a bilateral alliance
with the United States. The invitation survived a checkpoint. Acceptance
enabled passage in both directions, with 29 identical tables after restore.
Withdrawal ended that permission. The positive defense decision uses
controlled fixtures. The [participation model](../spec/06_ai_and_events.md#defensive-participation)
still lacks strategic force values and a reference war replay.

For bilateral passage run `python -m pytest -qs tests/production_access.py`
from SP2. The opening agreement between 79 and 156 enabled both routes.
An order from 181 to a region controlled by 142 failed before the request
and while consent was pending. After acceptance the same group entered
peacefully. All 25 tables matched after restoring immediately before the
border crossing. In a separate restore, withdrawal stopped entry and the
next order was refused. The [SDK and original text differ on stopping](../spec/05_military_and_covert.md).

For two-way aid verification run `python -m pytest -qs tests/production_aid.py`
from SP2. The two player proposals survived a pending save and restore.
Spain declined Albania's request and accepted the offer in the opposite
direction. All 26 tables matched on day 16. The
[ledger and donor model](treasury_and_diplomacy.md#voluntary-economic-aid)
document the positive donor case covered by fixtures only.

For the native menu check set `OPENPOWER_NATIVE_MOVEMENT_ONLY=1` and
`OPENPOWER_NATIVE_MENUS_ONLY=1` before running the native smoke below.
Leave foreign management off to check cancellation without dispatch
and the Empire legend's allied country selection.
With `OPENPOWER_NATIVE_QUICK_ORDERS=1` in a fresh session, the same
right-click target on Aragon opened the twelve proposals in the test. Each Confirm
produced one successful receipt and one new treaty. IDs 115–126 included
ten pending invitations and two immediately active embargoes. Albania
remained the player throughout. This checks creation against Spain while
paused. Later responses require a separate run.
Set `OPENPOWER_SP2_FOREIGN_MANAGEMENT=1` for a separate run to exercise
participant editing, server receipts and foreign responses for alliance,
access and aid.
Both runs used isolated profiles at 1280×720.

With `OPENPOWER_NATIVE_GROUP_ORDERS=1` and the movement-only flag,
double-clicking the marker opened group 7. Ctrl selection survived sorting.
Listing, withdrawing and disbanding units 41 and 44 produced two receipts
per operation. Training showed a 21,000 quote for 30 days. Cancelling sent
nothing. Confirming submitted one order for both units. Both training entries
disappeared after disbanding. With the same flag set to `mixed`, units 32 and
41 showed 5,217,000 and a maximum of 60 days. A separate installed-world
test compared all 29 tables on days 30, 59 and 60 after a day 29 restore.

With `OPENPOWER_NATIVE_FACTORY=domestic` and the movement-only flag,
typing zero cleared the production quote. Typing three quoted 15,000
and an estimated 11 days. Neither edit issued an order. Enroll changed
the displayed allowance from 3,687,703 to 3,687,700. Hold and resume
kept that debit. Cancellation restored the opening allowance and
working-age population. See [order quantities](../spec/native_client.md#order-quantities).

With `OPENPOWER_NATIVE_MARKET_STOCK=1` and the movement-only flag,
the Military Buy button opened the used-equipment window with the first
available unit type. Selecting Australia's M113 lot sent no command.
Typing 485 for a lot of 484 cleared the quote. Typing three quoted
2,107,125. One click on Buy generated one executed military receipt and
reduced the available quantity from 484 to 481. The 1280×720 capture shows the
seller, quantity, unit cost and total in the original controls. A model
preview is still unavailable.

With `OPENPOWER_NATIVE_GROUP_ORDERS=reserve`, the capital deployment
excluded unit 41, already in training, and dispatched unit 44. With
`OPENPOWER_NATIVE_GROUP_ORDERS=deploy`, both units entered deployment
with separate receipts. These runs used isolated profiles at 1280×720.
See the [command matrix](../command_verification.md) for the wider synthetic sweep.

The status-only run also opens View units list from group 7, checks the
complete row set, sorts quantity, selects Infantry in the type combo and
clicks the largest personnel record. L opens the national roster and
closes it on the next key press. The separate full native run lists
unit 14 for sale, removes the listing and disbands it in an isolated world.
For original slot references and known gaps see the
[unit list binding](../spec/native_client.md) and
[verification matrix](../capability_verification_matrix.md).

| Check | Observed result | Scope |
| --- | --- | --- |
| Unit flag atlas | The isolated live GPU run on an RTX 5060 Ti added five owners after loading 200. Median 1.515 ms against a 15 ms limit. All 205 decoded owner colors and the live filtering check passed. | The engine test now uses unique 256 × 160 temporary RGBA PNGs. The previous check depended on an absent Base flag directory. These timings are specific to the synthetic inputs. |
| OpenPower fast and GPU-enabled verification | 47 fast and 2,708 verification tests passed, 11 skipped, two deselected. 13 architecture contracts kept. | Repowise checked 1,237 paths including the working tree with a warning verdict. Security passed for the eight-commit range, 82 files. Static typing reported zero errors and 5,752 warnings. |
| SP2 fast and verification | 109 fast and 2,335 verification tests passed, including the [command matrix](../command_verification.md), third-country declarations, AI option authorization, autosave ownership and recovery, reserve map drops, managed fleet deployment and procurement, competing production orders, recovery after debt repayment, import credit, automatic orders, economic strength, public trade, upkeep isolation, alliance entry and sponsorship, foreign declarations, war and election news, offshore orders, fleet assignments, military navigation, interim service recovery, tax retry persistence, joint embargoes, withdrawal during suspension, live IMF eligibility, grant caps, combined commitments and production capacity. | The verification suite emitted 116 pyglet deprecation warnings. |
| Market and treaty regression checks | 177 focused tests passed, including 100 generated market cases and an installed investment replay. The [native import check](#private-import-request-and-tax) passed at 1280×720. | The active request and credited amount use separate snapshot fields. The requested volume updates between markets. |
| Battle and unit controls | Six native 1280 × 720 runs passed. Military More cleared the group filter and opened the country list. The land, relief, mixed defense, fleet attack and fleet response cases opened exact map markers. | The battle window covers the clock at this resolution. The mixed defense case issued a live retreat to arena 3 only. |
| Native defense regression | In the 1280 × 720 SP2-only client, a player order put Albania in control of region 878 at minute 13,289. Greece recovered it at minute 56,489 after the player retreated from arena 3. The smoke run passed. | `OPENPOWER_NATIVE_MOVEMENT_ONLY=1`, `OPENPOWER_NATIVE_ATTACK_ONLY=defense`, `OPENPOWER_SP2_FOREIGN_MANAGEMENT=1`. This exercises defense on the client. The separate Greek offensive tests use server sessions. |
| Country unit lists | All 9,362 installed records for 174 owners and 20 empty country lists were checked with the row renderer. The checks covered all 540 listings. Each foreign target was also checked from the unchanged Albanian view. | These are owner-specific presentation fixtures. They do not reassign controllers or validate text clipping at every resolution. |
| [Managed land advances](../spec/05_military_and_covert.md#managed-land-advances) | 100 generated graphs and 621 directed border cases cover the candidate filter. The installed Greek scenario matched all tables before the first decision, across movement and after combat began. The last comparison reached day 30 with 33 tables. | Only the declaration was staged. Existing defense, active-war and human authority checks still apply. |
| Installed military scenarios | Seven tests passed in 141.79 s across field defense, naval movement and combat, and peace. The mixed land and sea scenario matched all 31 tables across engagement and withdrawal reloads. | In the separate two-fleet response, all 30 tables matched at both encounters and day 60. |
| Installed economy regressions | Fourteen checks passed in 112.74 s across investment, embargoes, public membership, treaty charges, regional production, economic strength, tax, funding and public orders. | Run `python -m pytest -qs tests/production_embargo.py tests/production_membership.py tests/production_treaties.py tests/production_economy.py tests/production_funding.py tests/production_public_trade.py tests/production_increase_replay.py`. |
| Public sector orders | 32 foreign administrations hit spending limits on 432 and 430 requests on the first two markets. The human country's manual order survived. All 27 tables matched daily after restore. | [Production replay](treasury_and_diplomacy.md#public-sector-trade-orders) with country 13. |
| Delivery and restore | 101 focused tests passed in 24.68 s. Two foreign orders shipped on their quoted days 16 and 26, with all 28 and 29 tables matching after reload. The native client showed 11 days, N/A on hold and 11 on release for the domestic order, and 16 days for the import. | Current capacity and research. Hypothesis compared 120 queues to a daily allocator. Changing capacity and partial intervals can shift dates. |
| Managed five-year session with recovery after repayment | All 24 continuation checks passed with 193 foreign administrations, 11,725 fiscal reviews, 1,242 accepted orders and 44 interim reopenings in 423.75 s. | [Sixth-year comparison and limitations](treasury_and_diplomacy.md#reopening-after-debt-repayment). |
| Managed five-year session with synchronized requests | All 24 continuation checks passed with 193 foreign administrations, 11,725 fiscal reviews, 1,240 accepted changes and 91 active new agreements in 417.91 s. | [Fiscal outcomes and reserve checks](treasury_and_diplomacy.md#five-years-with-synchronized-requests). Headless production adapter. |
| Managed five-year session with import credits and live strength | All 24 continuation checks passed with 193 foreign administrations, 11,725 fiscal reviews, 1,233 accepted changes and 87 active new agreements in 417.92 s. | [Service gaps and debt](treasury_and_diplomacy.md#five-years-with-import-credits-and-live-strength). Headless production adapter. |
| Managed five-year session with public orders | 24 continuation checks passed with 193 foreign administrations, 11,725 fiscal reviews, 1,227 accepted actions and 90 active new agreements in 412.21 s. | [Full results and remaining service gaps](treasury_and_diplomacy.md#five-years-with-public-orders). Headless production adapter. |
| Managed five-year session with interim recovery | All 24 continuation checks passed with 193 foreign administrations, 11,727 fiscal reviews, 1,252 accepted changes, 40 interim reopenings and 89 new active agreements in 414.82 s. | [Outcomes](treasury_and_diplomacy.md#five-years-with-early-service-recovery) and [paired year-six continuation](treasury_and_diplomacy.md#reopening-between-annual-reviews). Headless production adapter. |
| [Managed five-year session with declarations](#foreign-declaration-check) | Player 1 and 193 foreign administrations reached day 1,826 in 486.62 s with 24 matched continuations. Five wars ended, including one with country 184 defending 86. Military access agreement 115 and alliance 152 were active after the final reload. The save retained 33 tables and 193 decision clocks. | 11,727 fiscal reviews, 1,219 accepted changes and 165 recorded elections with 165 captured capital positions. Five declaration and five ceasefire reports survived the last save. At the final sample 46 foreign countries had at least one basic service ratio at zero. One installed trajectory does not establish balance. |
| Managed five-year session before autonomous war initiation | 193 foreign administrations reached day 1,826 in 429.37 s. All 24 continuation comparisons passed. There were 11,725 fiscal reviews, 1,242 accepted changes and 165 recorded elections. The final state included 76 active development offers, 15 active economic offers and one new alliance. | [Foreign alliance check](#foreign-alliance-check). At the final sample 49 foreign countries still had at least one basic service ratio at zero. These results establish continuity, not economic balance. |
| Managed five-year session with current IMF needs before interim recovery | 193 foreign administrations, 11,729 fiscal reviews, 1,210 accepted changes and 24 successful continuation checks in 411.67 s. 89 new partnerships were active. Singapore's invitation remained pending. | [Matched results](treasury_and_diplomacy.md#matched-managed-runs-with-current-imf-needs). The test used the production session adapter with headless services. |
| Managed five-year session before the IMF revision | 193 managed countries completed 1,826 days in 415.05 s. All 24 continuation checks passed. 73 development and 15 economic agreements were active. The player retained control of Guinea's invitation. | [Balances, coverage and limitations](treasury_and_diplomacy.md#five-years-with-economic-partnerships). The player did not manually play five years in the graphical client. |
| Partnership and server checks | Eleven installed-world tests covered tax, production, economic offers, public membership, development, responses, treaty import and foreign aid. Extended and full-world fixtures each reached day 1,826. Pilot runs with 0, 1 and 10 controllers reached day 730. | An earlier 365-day run with 193 managed countries recorded 2,351 fiscal reviews, 445 accepted changes and four elections. It generated no new development or economic invitations with country 1 under manual control. The US fixture covers those invitations. |
| Cell groups | Two mission replays passed. Three native runs checked single and grouped orders. | These checks predate the economic proposal change. |
| Earlier installed world and UI probes | Seven production tests passed for missions, partnerships, development, treaties, aid, access and alliances. Separate 1280×720 native checks exercised the mission outcome, research refusal in Mail and the graph. | The original GML audit checked 17 Relations paths, 60 Treaty Details paths, 24 mission draft paths and 27 outcome paths. Each probe checks a particular route through a window. |
| Military regression suite | 88 checks passed in 146.87 s across market import, trading, deployment, government decisions in war, peace, field defense and restoration. The later naval run recalled three Australian lots on continuation. Settlement before review left 540 offers. | `python -m pytest -qs tests/test_market_save_decoder.py tests/test_military_commerce.py tests/test_reserve_planner.py tests/test_war_positions.py tests/production_market_stock.py tests/production_delivery.py tests/production_inventory.py tests/production_field_defense.py tests/production_peace.py` |
| [Defensive participation](../spec/06_ai_and_events.md#defensive-participation) | The US attracted 21 volunteers, including Canada, at declaration. In a second world Canada joined country 80 on day three after a separate peace. All 31 tables matched daily for 20 days after restore. The Bahamas issued a military access invitation after US entry in a separate scenario. Both native responses persisted. | See the [193-country sweep](../capability_verification_matrix.md). The conflicts were arranged. Foreign controllers made their own decisions about joining, inviting and responding. |
| [Player unit designs](../spec/native_client.md#player-unit-designs) | Open MIL, Design, New Design. Choose a type, enter a name, adjust unlocked characteristics and confirm. Open Build to order the new model. The native Argentina test registered and ordered a vehicle quoted at $1,101,500. A separate US run covered all 19 types, cancellation and one delivery after reload. | Cosmetic model parts and 3D display are deferred. Use `OPENPOWER_NATIVE_FACTORY=design` with `OPENPOWER_NATIVE_MOVEMENT_ONLY=1` for the native check. |
| [Managed equipment orders](../spec/06_ai_and_events.md#wartime-equipment-orders) | The Bahamas bought two used units and Argentina ordered 25 of a new domestic design. Production finished in 93 days and deployment in 99. With air stealth locked, Argentina ordered the existing design in 65 days and deployed in 83. With type-8 listings withdrawn, Italy produced 25 for the Holy See in 50 days and deployment finished in 66. All three runs matched 32 tables daily after restore. | A separate sweep staged an isolated war against the US for each of 193 foreign buyers. All 59 orders passed validation, including three new designs and twelve naval acquisitions. Declarations and early peace were staged for these checks. |
| Initial market and foreign reserves | All eight local captures supplied verified listings. A controlled purchase by country 9 left an unlisted ground reserve. The administration deployed it to region 115 and finished after restore. All 27 tables matched between one-step and split-step runs. | [Deployment rules](../spec/05_military_and_covert.md#managed-reserve-deployment). The purchase was injected through the authorized server handler. |
| Unit costs after roster changes | Nine installed-world tests passed in 119.04 s. They covered training, sales, procurement, deployment, fleet movement and land combat. Withdrawing a listing after restore recovered the original expense even when the discount exceeded the imported quote. | [Upkeep isolation](../spec/05_military_and_covert.md#annual-roster-expenses). A [five-year rerun](treasury_and_diplomacy.md#five-year-comparison-after-military-expense-changes) matched 28 tables and all metadata except the save timestamp. Extended wartime spending still needs testing. |
| Budget and settlement | The four-program native edit changed approval and 193 diplomatic pairs. A separate three-program order produced a first settlement difference of −39.109 million. Five production funding and economic tests passed in 34.04 s. | [Verification and limitations](../capability_verification_matrix.md). The three-program branch matched all 25 tables after restore. |
| Updated globe menus | Native 1280×720 checks cover Thematic Maps, Quick Treaty, Relations, multi-group Move with save and restore, and Merge with 18 surviving records. The three-level production menu marked the active resource and both tested choices matched the GPU readback. All 18 BYOD checks passed. Two checkpoints during fortification matched all 24 tables. | [Detailed checks](../capability_verification_matrix.md). Fixtures select all 27 resource IDs. Native clicks cover the first and last. |
| Naval attack | The original Attack action on an inspected fleet led to Oceanic Battle and Retreat in the 1280×720 client. The installed headless session matched 31 tables on day 73. | [Fleet check](#fleet-check). Ship positions on the globe still update at waypoints and contact. |
| Land attack | Both Attack on a visible group and confirmation of Move into neutral territory reached an active arena through native controls. The restored BYOD session concluded on day 234 and survived another save/load. | One representative conflict. An alternate checkpoint branch withdrew the attacker with control remaining with the defender. The live client also verified manual posture, Full Assault, retreat and the battle summary. The 234-day branch reconciled all eight loss counters with roster changes. |
| Extended and full world | Both reached day 1,826 with checkpoint checks in 92.59 s and 257.19 s respectively. The world run reported 21,911 scheduled turns and a peak working set of 192,815,104 bytes. | The full world ended at −17.805 trillion aggregate cash. No long-term solvency claim. These fixtures omit installed event rates. See the separate production event and aid checks. |
| Pilot | The 0, 1 and 10 controller trials reached 730 days in a combined 276.54 s. They reported 0, 24 and 224 reviews respectively, with 0, 2 and 11 personal income tax actions. | Explicit controller grants. No rejected action, reversal or breach of the daily reserve floor. |
| Managed development offers before batching | 193 foreign administrations reached day 1,826 in 626.70 s. The server recorded 11,731 reviews, 1,253 accepted actions, zero rejections, 165 elections, 57 economic events and 73 active new agreements. | 24 checkpoint comparisons passed. At day 1,826, 158 countries owed 7.650 trillion in total and 62 foreign countries had at least one unfunded service. The earlier variant without the affordability check had 64. |
| Earlier managed world with ranked funding and recovery | 193 foreign administrations reached day 1,826 in 593.57 s with the service recovery rule. The server recorded 11,731 reviews, 1,267 accepted actions, zero rejections, 165 elections and 57 economic events. | All 24 checkpoint comparisons passed through the following day. The player kept country 1 at 30% personal tax and retained all ten manual spending ratios. |
| Native budget restore | In a 1280×720 session with 193 foreign controllers, nine accepted foreign budgets changed 79 spending fields. The client matched each amount against the receipt owner’s country. | Both the setup load and F4 restored all spending ratios and controllers. The ten player ratios stayed unchanged. |
| Earlier single-field funding reactions | 193 foreign administrations reached day 1,826 in 566.28 s with a peak working set of 201,752,576 bytes. The server recorded 11,103 reviews and 4,865 accepted actions. | One new packet can replace ten individual actions. Compare actual program changes separately. |
| Earlier fiscal response | Before the program effects, day 1,826 took 559.38 s with a peak working set of 206,286,848 bytes. The server recorded 11,103 reviews and 4,867 accepted actions. | Same player, calendar and installation. |
| Matched baseline before fiscal response | 193 foreign administrations reached day 1,826 in 552.80 s. The server recorded 11,209 reviews, 4,296 accepted actions, 165 elections and 57 economic events. | 24 checkpoint comparisons through the following day. The player retained exclusive control of country 1. |
| Earlier managed world | 193 foreign administrations reached day 1,826 with 11,140 reviews, 4,781 accepted decisions and 165 election records. All tables and control state agreed after each sampled save and continuation. | One monitored process, 23 samples, peak working set 202.3 MB. |
| High speed | All 129 receipts arrived. Repeated command latency to the polling client was 93 ms median, 298 ms p95 and 411 ms maximum. | One isolated 22-second run without rendering. Day commits took 164 ms median. See the [interval breakdown](capability_verification_matrix.md#responsiveness-sample). |
| Native Windows client | The original 1280×720 run and a repeat with emulated 150% scaling (1684×1031 framebuffer) passed 207 actions with only SP2, including 36 panel openings, priority changes, cancellation and restoration. The separate 201-action menu run exercised the globe. It applied the four-program budget, restored from setup, selected two resources, opened four treaty drafts and inspected Relations. The earlier 178-action run included 36 panel openings and Event_Log navigation. | Foreign management off. In-game F4 replacement was checked in an earlier run. No physical HiDPI result. |
| Local reference checks | 92 template trees, nine engine row templates, the module-owned lstEventLogItem, frmUnitListItem, lstUnitSplitItem, lstUnitProductionItem and lstUnitDeployItem rows, and 36 registered entries. Production checks cover readiness, routes, military access, economic aid, land merge, combat, delivery, market restrictions, diplomacy, national indicators, regional inputs, tourism funding, economic events and tax settlement. | See [control inventory](../ui_port_inventory.md) and [verification matrix](../capability_verification_matrix.md). |

## Functional release blockers

Complete player workflows and foreign decision-making before tuning balance.
Prioritize reproducible failures in command delivery, controller authority,
gameplay effects, save restoration and native interaction. Use the
[command matrix](../command_verification.md) to locate gaps. Keep the human
country under manual control.

1. **Control coverage.** Confirm a GML path or SDK handler for each transition.
   A successful window open cannot verify the command, receipt and snapshot.
   Verify the remaining battle visuals and settings controls. The
   [country roster](#scrolling-the-unit-list) passed at three scales. [Six registry
   entries](../ui_port_inventory.md#six-registry-entries-without-direct-template-evidence)
   lack a verified direct template. Keep government replacement and
   election overrides disabled pending verified bilateral and atomic effects.
2. **Military and diplomacy.** Multi-group overland movement, domestic
   and foreign delivery, land group merge, split and a used equipment sale are covered. Verify travel time,
   naval contact timing and coalition withdrawals, [capacity interruptions](#interrupted-production)
   driven by the economy, treaty changes and simultaneous reserve placement
   during combat. Training costs and course lengths still use fallback values.
3. **Foreign countries.** Management is opt-in for new worlds through
   `OPENPOWER_SP2_FOREIGN_MANAGEMENT=1`. Checkpoints preserve the setting.
   The player's advisers stay off. Foreign countries can now raise and
   reduce all ten spending ratios and initiate [development agreements](../spec/06_ai_and_events.md#development-partnerships).
   Foreign administrations can [join or propose alliances](../spec/06_ai_and_events.md#foreign-alliances).
   Eligible foreign countries can also join [public partnerships](../spec/06_ai_and_events.md#joining-public-partnerships).
   Their [public commodity orders](../spec/03_economy_and_budget.md#public-commodity-orders)
   now use expected receipts and remaining annual spending capacity.
   Supply shortages can prompt [economic offers](../spec/06_ai_and_events.md#economic-partnership-proposals).
   On new v7 imports the [reserve review](../spec/06_ai_and_events.md#deploying-available-equipment)
   can deploy unlisted units in peacetime and recall eligible offers when
   a principal continues a war. [Wartime procurement](../spec/06_ai_and_events.md#wartime-equipment-orders)
   covers listed stock, domestic upgrades and partner designs. Managed countries
   can [initiate conflicts](#foreign-declaration-check), join an existing
   defense and negotiate passage. Naval orders use the same review.
   Check simultaneous plans and exact coastal eligibility against
   independent reference sessions.
   Exercise independent economic, diplomatic and military scenarios. Check
   that controllers respond to changes in eligibility, can finish the
   actions they start and never assume the human player's authority.
4. **Responsiveness and compatibility.** Measure simulation, IPC and native
   rendering independently. Test physical display scaling and a fresh
   installation. Use a fresh BYOD world for corrected v7 treaty terms and
   region keys. Older saves retain their own terms and accounting format.

## Deferred balance evidence

Revisit these observations after the essential mechanics and foreign AI
workflows are functional. Keep the reference series separate from the
functional pass criteria.

The [latest five-year managed run](treasury_and_diplomacy.md#reopening-after-debt-repayment)
ended with 149 of 194 countries in debt totaling 7.531 trillion. Across
the last eight settlements, four had a primary deficit and 29 lost cash
after interest. In 49 foreign countries at least one of healthcare,
education, infrastructure and telecom received zero funding at the
endpoint. Across these services, 206 of 772 foreign lines received 5%
or less. [Earlier reopening](treasury_and_diplomacy.md#reopening-between-annual-reviews)
improved the count at zero but did little for low funding. Long-term
balance remains open.

**Economy and policy feedback.** The first settlement now separates
policy interest from debt service and includes player tax changes.
At day 344.25 the [production sessions](treasury_and_diplomacy.md#free-play-against-the-eight-usa-captures)
left 912.573 billion in excess net cash with manual governments and
1,335.371 billion with 193 foreign administrations. In both sessions
the US alone retained about 493 billion too much. The earlier economic
fixture produced a different gap of 770.765 billion. Reconcile [orders
and market access](treasury_and_diplomacy.md#order-timing-through-day-344),
program costs, missing aid agreements and non-budget transactions
before tuning.

## Verification boundaries

The native movement exercise with foreign management enabled selects two
parked groups using Shift and Ctrl. Both prepare for four days. Group 7
arrives on day eight and group 6 on day nine. Each receives a separate
receipt. The check compares both groups after loading from setup and
after replacing the running session. The production movement test also
compares every table on the day after departure and after arrival. It
detected 329 minutes of pre-game military credit in the first update.
New imports now initialize that cursor from the starting whole minute.

For the local day-zero map, an independent reverse traversal agreed
with all 1,095 capital-route decisions across 116 countries. There were
1,092 reachable origins with paths of 1–21 stops, including 55 pairs
of endpoints connected by a water crossing. Three more were separated
by controller restrictions.
The check uses the same diplomatic permissions as the server. It verifies
reachability, not the diplomacy model or the optimal cost of each route.
It excludes 341 groups already in the target region and one group without
a controlled capital target.

The full native run opened a receipt with the original per-row View
button and acknowledged the existing generic message dialog. The
two-group run found adjacent 66×18 View and Delete controls on both
receipts with an 18-pixel row stride. On deletion the other message took
the vacated row. Viewing and deleting did not send gameplay commands.
The 1280×720 native invitation check loaded the same staged military
access request twice on the installed day-zero world. Viewing it in Mail
opened Treaty Details without a command or membership change. Accept
and Reject each produced one executed command. Only Accept activated
treaty 115. Both choices removed the pending invitation. After F3, F10
and loading quick, each complete treaty table matched its pre-save state.
This checks the player's response. The fixture supplied the offer and
foreign management was off.

The second native check loaded Kuwait's autonomous day-one offer. The human United States accepted in one branch and refused
in the other. Each response survived a quick save, return to setup and
reload with the same treaty table. The GML list shows Kuwait active and USA pending in full.
The estimated US share was $119.8 million per year. The earlier military access test creates its own
proposal. The development test creates no order on behalf of the sponsor.

The extended, world, managed and pilot runs cover the fiscal simulation.
The world and pilot fixtures construct the simulation tables independently
of the production world provider. They do not verify imported graph routing.
The earlier 1,826-day managed-world run predates the routing tables and
military cursor correction. Treat its memory measurements as historical.
The managed run with interim recovery compared the 28 final tables and controller state through another day. Four production economy checks
and the event continuation check passed in 38.38 s. The current alliance, access, aid and movement checks passed separately in 197.48 s (seven tests). The short high-speed probe measures day settlement separately from the client.

New v7 worlds expose nine regional event probabilities, tourism, 27 raw resource volumes and
the saved national production multiplier. Checkpoints predating those
fields keep aggregate accounting. Fast, verification
and native checks cover the UI changes. The large-change health gate still
flags complex code including widget placement and anchor resolution. SP2
health identifies diplomatic dispatch as a major maintenance risk.

The default native capture contains 18 budget and eight economic health
controls of type button, invisible button or numeric input. Subtracting
the window origin obtained from the title exit, all 26 input rectangles
match resolved template controls. Read the [control audit](../ui_port_inventory.md)
for the unverified entries. No full visual parity claim follows from this test.

### Managed war over a year

On the local Windows run the defender withdrew consent at minute 6,089
and peace settled at 29,129. The nine comparisons agreed through 29
tables on day 365. The loop took 126.50 seconds with 2,351 fiscal reviews
and a peak process working set of 193,794,048 bytes. This measures a
headless simulation including checkpoints. It does not measure UI latency.

The local endurance harness uses the same installed world and `create`
helper as `tests/production_peace.py`. Run alone with four Polars threads
in an isolated temporary profile. The standard world and pilot checks
exercise different populations and control policies.

1. Enable foreign management for new-game creation only. Select country
   177, set speed five, advance 0.1 seconds and declare war on 45 on
   pause. Preserve 240 pending minutes across all subsequent boundaries.
2. Advance by 0.6 seconds per game day. On day 6, after the foreign
   principal has withdrawn consent, offer peace as the player. Leave the
   two occupied regions to the defending groups. Check the first return
   of military control on day 9 (534) and the second on day 11 (535).
3. Require two military recovery reports and an inactive war by day 20.
   Expect two foreign responses, withdrawal of consent and settlement.
   Earlier runs predated defensive movement and used a day 340 treaty.
4. Save on days 5, 8, 10, 19, 35, 90, 180, 270 and 364. Restore
   paused, resume and advance six times by 0.1 seconds. Compare with
   the uninterrupted branch after the next day. Check the clock, all
   tables, controller registry and grants, event history, response
   counter and fiscal diagnostics. Continue from the restored branch.
5. At each checkpoint and on day 365 check the player's tax and spending
   ratios against the initial values, 193 foreign grants, finite country
   balances, 2,604 territories and both classifications of each regional
   and national population. Record the process working set and peak.

## Reproduction on Windows

Start in a fresh PowerShell session in OpenPower with the SP2 module configuration. Run one graphical
session at a time. Run the timing probe separately on an idle machine.

```powershell
$engine = (Get-Location).Path
$env:PYTHONUTF8 = '1'
$python = Join-Path $engine '.venv/Scripts/python.exe'
$env:PATH = "$(Split-Path $python);$env:PATH"
$out = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $out | Out-Null
$env:OPENPOWER_USER_DATA_DIR = Join-Path $out 'profile'
Remove-Item Env:OPENPOWER_SP2_SAVE,Env:OPENPOWER_SP2_RESUME,Env:OPENPOWER_SP2_FOREIGN_MANAGEMENT -ErrorAction SilentlyContinue
& $python -m tools.quality check-fast
$env:RUN_MAP_RENDERER_GPU_CHECKS = '1'
$env:RUN_UNIT_ATLAS_GPU_CHECKS = '1'
& $python -m tools.quality verify
if ($LASTEXITCODE) { throw 'engine verification' }
Remove-Item Env:RUN_MAP_RENDERER_GPU_CHECKS,Env:RUN_UNIT_ATLAS_GPU_CHECKS
Push-Location ../OpenPower-SP2
$env:HYPOTHESIS_STORAGE_DIRECTORY = Join-Path $out 'hypothesis'
foreach ($mode in 'check-fast','verify','extended','world','pilot') {
    ./quality.ps1 -Mode $mode
    if ($LASTEXITCODE) { throw $mode }
}
$env:POLARS_MAX_THREADS = '4'
& $python tests/audit_simulation_rows.py --sites > (Join-Path $out 'row-sites.txt')
& $python -m pytest -qs tests/simulation_profile.py
if ($LASTEXITCODE) { throw 'day timing and continuation' }
$env:OPENPOWER_MANAGED_DAYS = '1826'
$env:PYTHONPATH = "$engine;$PWD/modules;$PWD/tests;$PWD"
& $python -m pytest -q tests/test_economics.py tests/test_market_restrictions.py tests/test_sp2_market_simulation.py tests/test_stabilization.py tests/test_public_trade.py tests/test_market_credits.py tests/test_treaty_finance.py tests/test_simulation_equivalence.py tests/test_economy_orders.py tests/test_sp2_country_economy.py tests/test_regional_economy.py tests/test_region_control.py tests/test_production_increase.py tests/production_increase_replay.py
if ($LASTEXITCODE) { throw 'market, automatic orders and economic strength' }
& $python tests/reference_trade_credits.py
if ($LASTEXITCODE) { throw 'fixed-order comparison' }
$saveFolder = & $python -c "from sp2_importer.discovery import discover_sp2_installation as find; print(find().mod_dir / 'save')"
if ($LASTEXITCODE) { throw 'source installation' }
& $python -m reference_timeline $saveFolder --final
if ($LASTEXITCODE) { throw 'independent fiscal comparison' }
& $python tests/reference_budget_reviews.py
if ($LASTEXITCODE) { throw 'budget review comparison' }
& $python tests/reference_unit_counts.py
if ($LASTEXITCODE) { throw 'unit strength comparison' }
& $python -m pytest -qs tests/production_cells.py tests/test_cell_groups.py tests/test_cell_orders.py tests/test_cell_effects.py
if ($LASTEXITCODE) { throw 'mission and checkpoint continuation' }
& $python -m pytest -qs tests/production_inventory.py
if ($LASTEXITCODE) { throw 'installed roster comparison' }
& $python -m pytest -qs tests/test_strategic_inventory.py tests/test_map_modes.py tests/production_strategic_inventory.py
if ($LASTEXITCODE) { throw 'strategic inventory and restore' }
& $python -m pytest -qs tests/production_split.py
if ($LASTEXITCODE) { throw 'split and restore' }
& $python -m pytest -qs tests/test_production_increase.py tests/test_economy_windows.py tests/test_economy_orders.py tests/production_increase_replay.py
if ($LASTEXITCODE) { throw 'production investment and restore' }
& $python -m pytest -qs tests/production_partnerships.py tests/test_partnership_responses.py tests/test_weapon_invitations.py tests/test_relation_series.py tests/test_sp2_diplomacy.py
if ($LASTEXITCODE) { throw 'diplomatic replies and history' }
& $python -m pytest -qs tests/test_imf_needs.py tests/production_economy.py
if ($LASTEXITCODE) { throw 'IMF, current receipts and restored tax response' }
& $python -X utf8 tests/reference_imf.py
if ($LASTEXITCODE) { throw 'IMF endpoint comparison' }
& $python -m pytest -qs tests/production_embargo.py tests/test_market_restrictions.py tests/test_embargo_responses.py
if ($LASTEXITCODE) { throw 'joint embargoes and market continuation' }
& $python -m pytest -qs tests/production_economic_cooperation.py tests/test_economic_cooperation.py tests/test_partnership_budget.py
if ($LASTEXITCODE) { throw 'economic partnership settlement and restore' }
& $python -m pytest -qs tests/production_development.py tests/production_research.py tests/production_membership.py tests/test_open_membership.py
if ($LASTEXITCODE) { throw 'development and research continuation' }
$env:OPENPOWER_MANAGED_DAYS = '1826'
$campaign = Join-Path $out 'five-years'
& $python -m pytest -qs tests/managed_world.py --basetemp $campaign
if ($LASTEXITCODE) { throw 'five-year managed session' }
Remove-Item Env:OPENPOWER_MANAGED_DAYS
$env:OPENPOWER_MANAGED_SLOT = Join-Path $campaign 'test_managed_free_play0/sp2/saves/managed'
& $python -m pytest -qs tests/managed_naval_audit.py
if ($LASTEXITCODE) { throw 'managed fleet accounting' }
& $python -m pytest -qs tests/managed_recovery.py
if ($LASTEXITCODE) { throw 'matched recovery continuation' }
Remove-Item Env:OPENPOWER_MANAGED_SLOT
& $python -m pytest -qs tests/production_naval.py tests/production_movement.py tests/production_access.py tests/production_alliance.py tests/production_delivery.py tests/production_procurement.py tests/production_treaties.py tests/production_aid.py tests/production_economy.py tests/production_funding.py tests/production_events.py
$env:PYTHONPATH = "$PWD;$PWD/modules;$engine"
& $python -m pytest -qs tests/production_debt.py
if ($LASTEXITCODE) { throw 'foreign debt and restore' }
& $python -m pytest -qs tests/test_military_withdrawal.py tests/production_withdrawal.py
if ($LASTEXITCODE) { throw 'military withdrawal and restore' }
& $python -m pytest -qs tests/test_region_control.py tests/production_liberation.py
if ($LASTEXITCODE) { throw 'region liberation and restore' }
& $python -m pytest -qs tests/test_annexation.py tests/test_regional_population.py tests/test_region_demographic_import.py tests/production_annexation.py
if ($LASTEXITCODE) { throw 'annexation through day 185 and restore' }
& $python -m pytest -qs tests/test_war_positions.py tests/test_war_opinions.py tests/production_peace.py
if ($LASTEXITCODE) { throw 'war decisions, liberation and restore' }
& $python -m pytest -qs tests/production_roster_rows.py tests/production_inventory.py::test_imported_inventory_coverage
if ($LASTEXITCODE) { throw 'country roster rows' }
& $python -m pytest -qs tests/test_land_objectives.py tests/production_land_objectives.py
if ($LASTEXITCODE) { throw 'directed land objectives and combat continuation' }
& $python -m pytest -qs tests/test_war_intervention.py tests/test_defense_access.py tests/production_intervention.py tests/production_defense_access.py
if ($LASTEXITCODE) { throw 'defensive entry, passage and player consent' }
& $python -m pytest -qs tests/test_design_editor.py tests/production_design_editor.py
if ($LASTEXITCODE) { throw 'player designs, production and checkpoint delivery' }
& $python -m pytest -qs tests/test_war_procurement.py tests/production_war_procurement.py
if ($LASTEXITCODE) { throw 'wartime equipment orders and delivery' }
& $python -m pytest -qs tests/test_market_save_decoder.py tests/test_reserve_planner.py tests/production_market_stock.py tests/production_delivery.py
if ($LASTEXITCODE) { throw 'market listing import and deployment' }
& $python -m pytest -qs tests/test_field_defense.py tests/production_field_defense.py
if ($LASTEXITCODE) { throw 'recapture, annexation cancellation and battle restore' }
& $python -m pytest -qs tests/test_field_contact.py tests/production_relief.py
if ($LASTEXITCODE) { throw 'simultaneous contact, third-country recovery and restore' }
& $python tests/audit_ui_layouts.py
if ($LASTEXITCODE) { throw 'installed GML templates and rows' }
Pop-Location
Remove-Item Env:POLARS_MAX_THREADS
$env:PYTHONPATH = $engine
$env:OPENPOWER_NATIVE_SIZE = '1280x720'
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = '1'
$env:OPENPOWER_NATIVE_IMPORTS = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'imports'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'automatic cereal order and import credit' }
Remove-Item Env:OPENPOWER_NATIVE_MOVEMENT_ONLY,Env:OPENPOWER_NATIVE_IMPORTS,Env:OPENPOWER_PANEL_SCREENSHOTS
$env:OPENPOWER_CONTROL_REPORT = Join-Path $out 'controls.json'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
& $python ../OpenPower-SP2/tests/audit_panel_controls.py $env:OPENPOWER_CONTROL_REPORT > "$out/control-audit.json"
$env:OPENPOWER_NATIVE_CELLS_ONLY = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'cells'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'cell orders and restore' }
Remove-Item Env:OPENPOWER_NATIVE_CELLS_ONLY
$env:OPENPOWER_NATIVE_SLOTS_ONLY = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'slots'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'named and quick checkpoints' }
$env:OPENPOWER_NATIVE_SLOTS_ONLY = $null
$env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = '1'
$env:OPENPOWER_NATIVE_EMBARGO = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'embargo'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'joint economic embargo and refusal in Mail' }
Remove-Item Env:OPENPOWER_NATIVE_EMBARGO,Env:OPENPOWER_SP2_FOREIGN_MANAGEMENT
$env:OPENPOWER_NATIVE_INVITATION = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'invitation'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'mail invitation and restore' }
$env:OPENPOWER_NATIVE_INVITATION = 'development'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'development'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'autonomous development invitation and restore' }
$env:OPENPOWER_NATIVE_INVITATION = 'economic'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'economic'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'economic invitation and restore' }
$env:OPENPOWER_NATIVE_INVITATION = 'defense'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'defense-invitation'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'co-defender passage and restore' }
Remove-Item Env:OPENPOWER_NATIVE_INVITATION
$env:OPENPOWER_NATIVE_MOVEMENT_ONLY = '1'
$env:OPENPOWER_NATIVE_FACTORY = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'procurement'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'foreign procurement' }
$env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = '1'
$env:OPENPOWER_NATIVE_FACTORY = 'partner'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'new-supplier'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'supplier approval and delivery' }
Remove-Item Env:OPENPOWER_SP2_FOREIGN_MANAGEMENT
$env:OPENPOWER_NATIVE_FACTORY = 'domestic'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'domestic'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'production queue edits' }
Remove-Item Env:OPENPOWER_NATIVE_FACTORY
$env:OPENPOWER_NATIVE_MENUS_ONLY = '1'
$env:OPENPOWER_NATIVE_PARTNERSHIP = '1'
$env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'reply'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'research refusal in Mail' }
$env:OPENPOWER_NATIVE_PARTNERSHIP = 'weapons'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'weapon-reply'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'weapon trade refusal in Mail' }
Remove-Item Env:OPENPOWER_NATIVE_PARTNERSHIP,Env:OPENPOWER_SP2_FOREIGN_MANAGEMENT
$env:OPENPOWER_NATIVE_RELATIONS_ONLY = '1'
$env:OPENPOWER_SP2_SAVE = & $python -c "import sys; sys.path.insert(0, '../OpenPower-SP2'); from sp2_importer.discovery import discover_sp2_installation as find; print(find().mod_dir / 'save' / 'usa_day_375_approx.gss')"
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'relations'
& $python -X utf8 ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'long-capture relation series' }
Remove-Item Env:OPENPOWER_SP2_SAVE,Env:OPENPOWER_NATIVE_RELATIONS_ONLY
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'map-menus'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'map menus' }
$env:OPENPOWER_NATIVE_STRENGTH_ONLY = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'strength'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'strategic strength overlay' }
Remove-Item Env:OPENPOWER_NATIVE_STRENGTH_ONLY
$env:OPENPOWER_NATIVE_QUICK_ORDERS = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'quick-orders'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'twelve quick treaty submissions' }
Remove-Item Env:OPENPOWER_NATIVE_QUICK_ORDERS
$env:OPENPOWER_NATIVE_WAR_OPINIONS = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'war-opinions'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'war declaration, reload and peace' }
Remove-Item Env:OPENPOWER_NATIVE_WAR_OPINIONS
$env:OPENPOWER_NATIVE_WAR_OBSERVER = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'war-observer'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'join each side from an observer checkpoint' }
Remove-Item Env:OPENPOWER_NATIVE_WAR_OBSERVER
$env:OPENPOWER_NATIVE_RELIEF = '1'
$env:OPENPOWER_NATIVE_DRAG = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'relief'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'third-country military control and event camera' }
Remove-Item Env:OPENPOWER_NATIVE_DRAG
$env:OPENPOWER_NATIVE_BATTLE_OBSERVER = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'battle-observer'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'observer contact and read-only battle window' }
Remove-Item Env:OPENPOWER_NATIVE_BATTLE_OBSERVER
Remove-Item Env:OPENPOWER_NATIVE_RELIEF
$env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = '1'
$env:OPENPOWER_NATIVE_PEACE = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'managed-peace'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'foreign peace offer, mail and explicit consent' }
Remove-Item Env:OPENPOWER_NATIVE_PEACE
$env:OPENPOWER_NATIVE_ATTACK_ONLY = 'defense'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'defense'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'counterattack, retreat, summary and military news' }
Remove-Item Env:OPENPOWER_NATIVE_ATTACK_ONLY
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'map-menus-managed'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'map treaty submissions and replies' }
foreach ($direction in 'offer', 'request') {
    $env:OPENPOWER_NATIVE_LIBERATION = $direction
    $env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out "liberation-$direction"
    & $python ../OpenPower-SP2/tests/native_client_smoke.py
    if ($LASTEXITCODE) { throw "liberation $direction" }
}
Remove-Item Env:OPENPOWER_SP2_FOREIGN_MANAGEMENT
$env:OPENPOWER_NATIVE_LIBERATION = 'annex'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'annexation'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'annexation menu, cancel, confirm and Empire transition' }
Remove-Item Env:OPENPOWER_NATIVE_LIBERATION,Env:OPENPOWER_NATIVE_MENUS_ONLY
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'map-actions'
$env:OPENPOWER_NATIVE_STATUS_ONLY = '1'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'group readiness' }
Remove-Item Env:OPENPOWER_NATIVE_STATUS_ONLY
$env:OPENPOWER_NATIVE_DRAG = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'globe-drag'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'rotate, box, cancel, group drop, restore and three zoom levels' }
$env:OPENPOWER_NATIVE_ATTACK_ONLY = 'confirm'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'neutral-drop'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'neutral drop cancellation and confirmed entry' }
Remove-Item Env:OPENPOWER_NATIVE_DRAG,Env:OPENPOWER_NATIVE_ATTACK_ONLY
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'map-actions'
$env:OPENPOWER_NATIVE_GROUP_ORDERS = '1'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'group order selection and receipts' }
Remove-Item Env:OPENPOWER_NATIVE_GROUP_ORDERS
$env:OPENPOWER_NATIVE_SPLIT_MOVE = '1'
$env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out 'split'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'split, move and restore' }
Remove-Item Env:OPENPOWER_NATIVE_SPLIT_MOVE
$env:OPENPOWER_NATIVE_EVENTS_ONLY = '1'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'economic event and camera' }
Remove-Item Env:OPENPOWER_NATIVE_EVENTS_ONLY
foreach ($choice in '1','confirm') {
    $env:OPENPOWER_NATIVE_ATTACK_ONLY = $choice
    & $python ../OpenPower-SP2/tests/native_client_smoke.py
    if ($LASTEXITCODE) { throw $choice }
}
$env:OPENPOWER_NATIVE_ATTACK_ONLY = '1'
$env:OPENPOWER_NATIVE_BATTLE_LIVE = '1'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'live battle' }
Remove-Item Env:OPENPOWER_NATIVE_ATTACK_ONLY,Env:OPENPOWER_NATIVE_BATTLE_LIVE
$env:OPENPOWER_NATIVE_MERGE_ONLY = '1'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'map merge' }
Remove-Item Env:OPENPOWER_NATIVE_MERGE_ONLY,Env:OPENPOWER_PANEL_SCREENSHOTS
$env:OPENPOWER_NATIVE_MULTI_MOVE = '1'
$env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = '1'
& $python ../OpenPower-SP2/tests/native_client_smoke.py
if ($LASTEXITCODE) { throw 'movement and foreign budgets after restore' }
Remove-Item Env:OPENPOWER_NATIVE_MOVEMENT_ONLY,Env:OPENPOWER_NATIVE_MULTI_MOVE,Env:OPENPOWER_SP2_FOREIGN_MANAGEMENT
$env:OPENPOWER_NATIVE_INCREASE_ONLY = '1'
foreach ($display in @('1280x720,1','1920x1080,1.5')) {
    $env:OPENPOWER_NATIVE_SIZE, $env:OPENPOWER_TEST_PIXEL_RATIO = $display.Split(',')
    & $python ../OpenPower-SP2/tests/native_client_smoke.py
    if ($LASTEXITCODE) { throw $display }
}
Remove-Item Env:OPENPOWER_NATIVE_INCREASE_ONLY
$env:OPENPOWER_NATIVE_RATES_ONLY = '1'
foreach ($display in @('1280x720,1','1600x900,1.25','1920x1080,1.5')) {
    $env:OPENPOWER_NATIVE_SIZE, $env:OPENPOWER_TEST_PIXEL_RATIO = $display.Split(',')
    $env:OPENPOWER_PANEL_SCREENSHOTS = Join-Path $out ("rates-" + $env:OPENPOWER_NATIVE_SIZE)
    & $python ../OpenPower-SP2/tests/native_client_smoke.py
    if ($LASTEXITCODE) { throw $display }
}
Remove-Item Env:OPENPOWER_NATIVE_RATES_ONLY,Env:OPENPOWER_TEST_PIXEL_RATIO,Env:OPENPOWER_NATIVE_SIZE
$env:POLARS_MAX_THREADS = '4'
& $python ../OpenPower-SP2/tests/free_play_latency.py
```

For the eight historical snapshots, follow the [sequential procedure](../extended_reference.md).
Leave unattended input isolation off when launching `main.py` for manual play.
